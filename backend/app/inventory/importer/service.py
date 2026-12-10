"""Import of an operator's network inventory workbooks into the inventory tables.

    run_import(session, source_folder)      the caller commits (or rolls back for a trial run)

Rules the import keeps
----------------------
* The Site ID is the key of a site. A row without one, or whose ID is used by another row, is not loaded: it goes to
  the reconciliation queue (``import_issues``) with its original values. Sites are never merged.
* Equipment rows carry only a site name. A row is linked when its name equals exactly one loaded site's name, ignoring
  case, spaces and punctuation. Every other row is held with its candidate sites.
* Rows describing the same site are loaded once when they agree and held when they differ.
* An asset is created only where the source supports that it exists; a field is filled only when the source states it.
* A blank source value never replaces a stored value, and a record marked as verified keeps every value it holds.
* Running the import again finds each site, asset and issue by its key and updates it: nothing is duplicated.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.inventory.importer import parsing as p
from app.inventory.importer.workbooks import (
    InventoryImportError, SourceFile, SourceRow, fingerprint, load_profile, open_source, profile_files, read_table,
)
from app.inventory.models import (
    Asset, AssetStatus, CoordinateStatus, EquipmentType, ImportBatch, ImportIssue, ImportStatus, IssueSeverity,
    IssueStatus, Operator, Region, Site, SiteTechnology, site_key,
)

log = logging.getLogger(__name__)

SITE_RECONCILIATION = "site_reconciliation"
EQUIPMENT_RECONCILIATION = "equipment_reconciliation"
GPS = "gps"
DATA_QUALITY = "data_quality"

ASSET_PREFIX = {
    "tower": "TOWER", "bts_bbu": "BTS", "rectifier": "RECT", "battery_bank": "BATT", "hvac": "HVAC",
    "diesel_generator": "GEN", "solar_power_system": "SOLAR",
}
EQUIPMENT_FIELDS = ("site_type", "tower", "rectifier", "modules", "batteries", "bts", "aircon", "genset", "solar",
                    "power_source", "meter_number")
CLOSE_MATCH = 0.8  # similarity above which another site name is offered as a candidate (never applied)


class RepeatImportError(InventoryImportError):
    """The same files were already imported with the same profile."""


@dataclass
class Issue:
    category: str
    code: str
    severity: str
    message: str
    row: SourceRow | None = None
    subject: str | None = None
    field_name: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    site: Site | None = None


def run_import(session: Session, source_folder: Path | str, profile: dict[str, Any] | None = None, *,
               force: bool = False) -> ImportBatch:
    """Read the workbooks named by the profile and bring the inventory tables in line with them.

    Raises ``RepeatImportError`` when the same files were already imported, unless ``force`` is set (the import is
    then repeated and changes nothing that is already in line). Nothing is committed here.
    """
    profile = load_profile() if profile is None else profile
    sources = {name: open_source(source_folder, name) for name in profile_files(profile)}
    return _Import(session, profile, sources).run(force=force)


def record_failure(session: Session, profile: dict[str, Any], error: BaseException) -> ImportBatch:
    """Keep a failed run in the import history. Only the kind of error is stored, never source content."""
    operator = session.scalar(select(Operator).where(Operator.code == profile["operator"]["code"].upper()))
    batch = ImportBatch(operator=operator, profile=profile["profile"], fingerprint="", source_files=[],
                        status=ImportStatus.FAILED, finished_at=_now(),
                        message=str(error) if isinstance(error, InventoryImportError) else type(error).__name__)
    session.add(batch)
    session.flush()
    return batch


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _same(a: Any, b: Any) -> bool:
    return p.name_key(a) == p.name_key(b)


class _Import:
    def __init__(self, session: Session, profile: dict[str, Any], sources: dict[str, SourceFile]):
        self.session, self.profile, self.sources = session, profile, sources
        self.vocab = p.Vocabulary(profile.get("vocabulary", {}))
        self.issues: list[Issue] = []
        self.counts: dict[str, Counter] = defaultdict(Counter)
        self.sites_by_name: dict[str, list[Site]] = defaultdict(list)
        self.held_by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.names: dict[str, list[dict[str, Any]]] = defaultdict(list)  # every site name -> candidates
        self.touched_assets: set[Asset] = set()

    # ------------------------------------------------------------------------------------------------- the run

    def run(self, *, force: bool) -> ImportBatch:
        s, profile = self.session, self.profile
        print_ = fingerprint(profile, list(self.sources.values()))
        self.types = {t.code: t for t in s.scalars(select(EquipmentType))}
        missing = sorted(set(ASSET_PREFIX) - set(self.types))
        if missing:
            raise InventoryImportError(
                "Equipment types are missing from the database (" + ", ".join(missing) + "). "
                "Run 'python -m app.inventory.seed' first.")
        earlier = s.scalar(select(ImportBatch).where(
            ImportBatch.fingerprint == print_, ImportBatch.status == ImportStatus.COMPLETED).order_by(ImportBatch.id))
        if earlier is not None and not force:
            raise RepeatImportError(
                f"These files were already imported with this profile (import batch {earlier.id}). Nothing was "
                "changed. Use --force to repeat the import; it will not create duplicates.")

        code = profile["operator"]["code"].upper()
        self.operator = s.scalar(select(Operator).where(Operator.code == code))
        if self.operator is None:
            self.operator = Operator(code=code, name=profile["operator"]["name"])
            s.add(self.operator)
        self.batch = ImportBatch(
            operator=self.operator, profile=profile["profile"], fingerprint=print_,
            source_files=[{"file": f.name, "sha256": f.sha256, "size": f.size} for f in self.sources.values()],
        )
        s.add(self.batch)
        s.flush()

        self.regions = {r.name: r for r in s.scalars(select(Region).where(Region.operator_id == self.operator.id))}
        self.sites = {x.site_key: x for x in s.scalars(select(Site).where(Site.operator_id == self.operator.id))}
        self.assets = {(a.site_id, a.asset_code): a for a in s.scalars(
            select(Asset).join(Site).where(Site.operator_id == self.operator.id, Asset.is_synthetic.is_(False)))}

        with s.no_autoflush:
            self._import_sites()
            s.flush()
            self._import_equipment()
            s.flush()
            self._report_assets_no_longer_in_source()
            self._store_issues()
        self.batch.counts = {group: dict(counter) for group, counter in sorted(self.counts.items())}
        self.batch.status, self.batch.finished_at = ImportStatus.COMPLETED, _now()
        s.flush()
        log.info("Inventory import batch %s completed: sites %s, assets %s, issues %s", self.batch.id,
                 dict(self.counts["sites"]), dict(self.counts["assets"]), dict(self.counts["issues"]))
        return self.batch

    def _table(self, table: dict[str, Any]) -> list[SourceRow]:
        rows = read_table(self.sources[table["file"]], table)
        self.counts["source_rows"][f"{table['file']} / {table['sheet']}"] = len(rows)
        return rows

    # ------------------------------------------------------------------------------------------- shared helpers

    def _issue(self, category: str, code: str, severity: str, message: str, row: SourceRow | None, *,
               field_name: str = "", details: dict[str, Any] | None = None, site: Site | None = None) -> None:
        details = dict(details or {})
        if row is not None:
            details.setdefault("source_values", row.cells)
        self.issues.append(Issue(category, code, severity, message, row, row.text("name") if row else None,
                                 field_name, details, site))

    def _finding(self, finding: p.Finding | None, row: SourceRow, field_name: str, site: Site | None,
                 category: str = DATA_QUALITY) -> None:
        if finding is not None:
            self._issue(category, finding.code, finding.severity, finding.message, row, field_name=field_name,
                        details={"value": row.pick(field_name)}, site=site)

    def _set(self, obj: Site | Asset, name: str, value: Any, row: SourceRow | None) -> bool:
        """Store a source value unless it is blank, unchanged, or the record is verified and already has one."""
        if value is None or value == "":
            return False
        current = getattr(obj, name)
        if current == value:
            return False
        if obj.is_verified and current not in (None, ""):
            self._verified_kept(obj, name, row)
            return False
        setattr(obj, name, value)
        return True

    def _set_key(self, obj: Site | Asset, name: str, key: str, value: Any, row: SourceRow | None) -> bool:
        """The same rule as ``_set`` for one key of a JSON column (specs, attributes, external_ids)."""
        if value is None or value == "" or value == []:
            return False
        current = getattr(obj, name)
        if current is None:
            current = {}
            setattr(obj, name, current)
        if current.get(key) == value:
            return False
        if obj.is_verified and current.get(key) not in (None, ""):
            self._verified_kept(obj, f"{name}.{key}", row)
            return False
        getattr(obj, name)[key] = value
        return True

    def _verified_kept(self, obj: Site | Asset, name: str, row: SourceRow | None) -> None:
        site = obj if isinstance(obj, Site) else obj.site
        what = "site" if isinstance(obj, Site) else f"asset {obj.asset_code}"
        self._issue(DATA_QUALITY, "verified_value_kept", IssueSeverity.NOTICE.value,
                    f"The verified {what} holds a different value for '{name}'; the stored value was kept.",
                    row, field_name=f"{what}:{name}", site=site)

    def _source(self, obj: Site | Asset, row: SourceRow, values: dict[str, Any]) -> bool:
        changed = False
        for name, value in (("source_file", row.file), ("source_sheet", row.sheet), ("source_row", row.row),
                            ("source_values", values)):
            if getattr(obj, name) != value:
                setattr(obj, name, value)
                changed = True
        return changed

    # ---------------------------------------------------------------------------------------------------- sites

    def _import_sites(self) -> None:
        rows = self._table(self.profile["site_list"])
        references = [(ref, self._table(ref)) for ref in self.profile.get("site_references", [])]

        by_key: dict[str, list[SourceRow]] = defaultdict(list)
        for row in rows:
            code = p.text_of(row.get("site_id"))
            if code:
                by_key[site_key(code)].append(row)
        listed_names = Counter(row.text("name").casefold() for row in rows)
        twins: dict[str, list[SourceRow]] = defaultdict(list)
        for row in rows:
            twins[p.name_key(row.get("name"))].append(row)
        region_use = Counter(row.text("region") for row in rows if row.text("region"))

        for row in rows:
            code, name = p.text_of(row.get("site_id")), row.text("name")
            if not name and not code:
                self._issue(SITE_RECONCILIATION, "site_row_without_name", "review",
                            "The row has neither a Site ID nor a site name.", row)
                continue
            if not code:
                self._hold_site(row, "site_id_missing", "The site has no Site ID. It was not loaded.")
                continue
            same_key = by_key[site_key(code)]
            if len(same_key) > 1:
                others = [r for r in same_key if r is not row]
                collision = any(p.text_of(r.get("site_id")) != code for r in others)
                self._hold_site(
                    row, "site_id_normalisation_collision" if collision else "site_id_duplicate",
                    ("The Site ID equals another row's once leading zeros, case and spaces are ignored. "
                     if collision else "The Site ID is used by more than one row. ") + "None of them was loaded.",
                    {"site_id": code, "other_rows": [
                        {"row": r.row, "name": r.text("name"), "site_id": p.text_of(r.get("site_id")),
                         "same_coordinates": (r.get("latitude"), r.get("longitude")) == (row.get("latitude"), row.get("longitude"))}
                        for r in others]})
                continue
            self._load_site(row, code, references, listed_names, region_use)

        self._reference_only_sites(references, listed_names, twins)
        self.counts["sites"]["held"] = sum(1 for i in self.issues if i.category == SITE_RECONCILIATION and i.code in (
            "site_id_missing", "site_id_duplicate", "site_id_normalisation_collision", "site_not_in_site_id_list"))

    def _hold_site(self, row: SourceRow, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self._issue(SITE_RECONCILIATION, code, "review", message, row, details=details)
        entry = {"name": row.text("name"), "site_id": p.text_of(row.get("site_id")) or None, "held": True,
                 "source": f"{row.file} / {row.where}"}
        self.held_by_name[p.name_key(row.get("name"))].append(entry)
        self.names[p.name_key(row.get("name"))].append(entry)

    def _load_site(self, row: SourceRow, code: str, references: list, listed_names: Counter, region_use: Counter) -> None:
        s, key = self.session, site_key(code)
        site = self.sites.get(key)
        created = site is None
        if created:
            site = Site(operator=self.operator, site_code=code)
            s.add(site)
            self.sites[key] = site
        changed = self._source(site, row, row.cells)
        changed |= self._set(site, "name", row.text("name"), row)
        changed |= self._set(site, "locality", row.text("locality"), row)

        region_name = row.text("region")
        if region_name:
            region = self.regions.get(region_name)
            if region is None:
                region = self.regions[region_name] = Region(operator=self.operator, name=region_name)
                s.add(region)
                self.counts["regions"]["created"] += 1
            if site.region is not region and not (site.is_verified and site.region is not None):
                site.region = region
                changed = True
            if region_use[region_name] == 1:
                close = [n for n in difflib.get_close_matches(region_name, [r for r in region_use if r != region_name], n=3, cutoff=0.85)
                         if region_use[n] > 1]
                if close:
                    self._issue(DATA_QUALITY, "region_possible_misspelling", "review",
                                "The region name is used by this site only and closely resembles another region. "
                                "It was loaded as written.", row, field_name="region",
                                details={"value": row.pick("region"), "similar_regions": close}, site=site)

        changed |= self._coordinates(site, row)
        count = p.whole_number(row.get("antenna_count"))
        if count is not None and count >= 0:
            changed |= self._set(site, "antenna_count", count, row)
        elif not p.is_blank(row.get("antenna_count")):
            self._issue(DATA_QUALITY, "antenna_count_not_a_number", "notice", "The number of antennas is not a number.",
                        row, field_name="antenna_count", details={"value": row.pick("antenna_count")}, site=site)

        have = {t.technology for t in site.technologies}
        for technology in p.technologies(row.get("technology")):
            if technology not in have:
                site.technologies.append(SiteTechnology(technology=technology))
                self.counts["site_technologies"]["created"] += 1
                changed = True

        name_cf = row.text("name").casefold()
        for ref, ref_rows in references:
            matches = [r for r in ref_rows if r.text("name").casefold() == name_cf] if listed_names[name_cf] == 1 else []
            if len(matches) != 1:
                continue
            match = matches[0]
            changed |= self._set_key(site, "external_ids", ref["serial_key"], p.text_of(match.get("serial")), row)
            differing = [f for f in ("locality", "region", "latitude", "longitude", "technology", "antenna_count")
                         if f in match.values and p.text_of(match.get(f)) != p.text_of(row.get(f))]
            if differing:
                self._issue(DATA_QUALITY, "site_reference_differs", "notice",
                            f"'{ref['file']}' differs from the site list in: " + ", ".join(differing) + ". The site "
                            "list values were loaded.", row, field_name=ref["serial_key"],
                            details={"reference_row": match.row, "reference_values": match.cells}, site=site)

        # Equipment rows are matched on the name the source gives the site, even if the stored name was changed by hand.
        entry = {"name": row.text("name"), "site_id": site.site_code, "held": False}
        self.sites_by_name[p.name_key(row.get("name"))].append(site)
        self.names[p.name_key(row.get("name"))].append(entry)
        self.counts["sites"]["created" if created else "updated" if changed else "unchanged"] += 1

    def _coordinates(self, site: Site, row: SourceRow) -> bool:
        c = p.classify_coordinates(row.get("latitude"), row.get("longitude"), self.profile["country"])
        changed = False
        for name, value in (("source_latitude", c.source_latitude), ("source_longitude", c.source_longitude)):
            if getattr(site, name) != value:
                setattr(site, name, value)
                changed = True
        self._finding(c.finding, row, "latitude", site, GPS)
        if c.finding is not None:
            self.issues[-1].details["value"] = row.pick("latitude", "longitude")
            if c.latitude is not None:
                self.issues[-1].details["used"] = {"latitude": c.latitude, "longitude": c.longitude}
        self.counts["coordinates"][c.status or "missing"] += 1
        if site.is_verified and site.latitude is not None:
            if (site.latitude, site.longitude) != (c.latitude, c.longitude):
                self._verified_kept(site, "coordinates", row)
            return changed
        status = CoordinateStatus(c.status) if c.status else None
        if (site.latitude, site.longitude, site.coordinate_status) != (c.latitude, c.longitude, status):
            site.latitude, site.longitude, site.coordinate_status = c.latitude, c.longitude, status
            changed = True
        return changed

    def _reference_only_sites(self, references: list, listed_names: Counter, twins: dict[str, list[SourceRow]]) -> None:
        """Sites that appear in a reference workbook but not in the site list: they have no Site ID."""
        found: dict[str, list[SourceRow]] = defaultdict(list)
        for _ref, ref_rows in references:
            for row in ref_rows:
                if row.text("name") and row.text("name").casefold() not in listed_names:
                    found[row.text("name").casefold()].append(row)
        for same in found.values():
            first = same[0]
            similar = [{"row": r.row, "name": r.text("name"), "site_id": p.text_of(r.get("site_id")),
                        "same_coordinates": (r.get("latitude"), r.get("longitude")) == (first.get("latitude"), first.get("longitude"))}
                       for r in twins.get(p.name_key(first.get("name")), [])]
            message = "The site is not in the Site ID list, so it has no Site ID. It was not loaded."
            if similar:
                message += " A site with a near-identical name is in the Site ID list; they were not merged."
            self._hold_site(first, "site_not_in_site_id_list", message, {
                "also_in": [f"{r.file} / {r.where}" for r in same[1:]], "similar_names_in_site_list": similar})

    # ------------------------------------------------------------------------------------------------ equipment

    def _link(self, row: SourceRow) -> Site | None:
        """The one loaded site whose name equals the row's name, or None with the row held for review."""
        key = p.name_key(row.get("name"))
        if not key:
            self._issue(EQUIPMENT_RECONCILIATION, "equipment_row_without_site_name", "review",
                        "The row has no site name.", row)
            return None
        sites, held = self.sites_by_name.get(key, []), self.held_by_name.get(key, [])
        if len(sites) == 1 and not held:
            return sites[0]
        if held:
            code, message, candidates = "equipment_site_held", (
                "The site with this name is held in site reconciliation, so the row cannot be linked yet."), self.names[key]
        elif sites:
            code, message, candidates = "equipment_site_ambiguous", "Several sites have this name.", self.names[key]
        else:
            close = difflib.get_close_matches(key, list(self.names), n=5, cutoff=CLOSE_MATCH)
            candidates = [entry for k in close for entry in self.names[k]]
            if not candidates:
                code, message = "equipment_site_unmatched", "No site has this name or a similar one."
            elif len(candidates) == 1:
                code, message = "equipment_site_close_match", "No site has exactly this name; one has a similar name."
            else:
                code, message = "equipment_site_ambiguous", "No site has exactly this name; several have similar names."
        self._issue(EQUIPMENT_RECONCILIATION, code, "review", message + " The row was not loaded.", row,
                    details={"candidates": candidates})
        self.counts["equipment_rows"]["held"] += 1
        return None

    def _one_row_per_site(self, rows: Iterable[SourceRow], fields: tuple[str, ...]) -> dict[int, tuple[Site, SourceRow]]:
        linked: dict[int, list[SourceRow]] = defaultdict(list)
        site_of: dict[int, Site] = {}
        for row in rows:
            site = self._link(row)
            if site is not None:
                linked[site.id].append(row)
                site_of[site.id] = site
        result: dict[int, tuple[Site, SourceRow]] = {}
        for site_id, same in linked.items():
            site, first = site_of[site_id], same[0]
            differing = sorted({f for other in same[1:] for f in fields
                                if f in first.values and f in other.values and not _same(first.get(f), other.get(f))})
            places = [f"{r.file} / {r.where}" for r in same]
            if differing:
                for row in same:
                    self._issue(EQUIPMENT_RECONCILIATION, "duplicate_rows_conflict", "review",
                                "Several rows describe this site and differ in: "
                                + ", ".join(first.labels.get(f, f) for f in differing) + ". None of them was loaded.",
                                row, details={"rows": places}, site=site)
                self.counts["equipment_rows"]["held"] += len(same)
                continue
            for row in same[1:]:
                self._issue(EQUIPMENT_RECONCILIATION, "duplicate_rows_identical", "notice",
                            "The row repeats another row for this site with the same values. It was loaded once.",
                            row, details={"rows": places}, site=site)
                self.counts["equipment_rows"]["repeated"] += 1
            result[site_id] = (site, first)
            self.counts["equipment_rows"]["linked"] += 1
        return result

    def _import_equipment(self) -> None:
        zone_rows: list[SourceRow] = []
        self.zone_of: dict[tuple[str, str], str] = {}
        for table in self.profile.get("equipment_sheets", []):
            zone_rows += self._table(table)
            self.zone_of[(table["file"], table["sheet"])] = table.get("zone") or table["sheet"]
        zone = self._one_row_per_site(zone_rows, EQUIPMENT_FIELDS)
        generator: dict[int, tuple[Site, SourceRow]] = {}
        if self.profile.get("generator_sheet"):
            generator = self._one_row_per_site(self._table(self.profile["generator_sheet"]), ("date", "make"))
        for site_id in sorted(set(zone) | set(generator)):
            site = (zone.get(site_id) or generator[site_id])[0]
            zone_row = zone[site_id][1] if site_id in zone else None
            generator_row = generator[site_id][1] if site_id in generator else None
            if zone_row is not None:
                self._site_details(site, zone_row)
                self._zone_assets(site, zone_row)
            self._generator(site, zone_row, generator_row)

    def _site_details(self, site: Site, row: SourceRow) -> None:
        v = self.vocab
        self._set_key(site, "attributes", "maintenance_zone", self.zone_of[(row.file, row.sheet)], row)
        self._set_key(site, "attributes", "region_section", row.section, row)
        self._set_key(site, "attributes", "power_source", row.text("power_source"), row)
        self._set_key(site, "attributes", "equipment_source", f"{row.file} / {row.where}", row)
        if row.text("site_type"):
            kind = v.lookup("site_types", row.get("site_type"))
            if kind:
                self._set(site, "site_type", kind, row)
            else:
                self._issue(DATA_QUALITY, "site_type_not_recognised", "review", "The site type is not a known value.",
                            row, field_name="site_type", details={"value": row.pick("site_type")}, site=site)
        meter, finding = p.parse_meter_number(row.get("meter_number"), v)
        self._set_key(site, "external_ids", "utility_meter_number", meter, row)
        self._finding(finding, row, "meter_number", site)

    def _reported_absent(self, site: Site, type_code: str, row: SourceRow) -> None:
        """The source says the site has none of this equipment: recorded on the site, no asset is created."""
        current = list((site.attributes or {}).get("reported_absent", []))
        if type_code not in current:
            self._set_key(site, "attributes", "reported_absent", sorted([*current, type_code]), row)
        if (site.id, f"{ASSET_PREFIX[type_code]}-1") in self.assets:
            self._issue(DATA_QUALITY, "asset_reported_absent", "review",
                        "The source now says the site has none of this equipment, but an asset is recorded. "
                        "The asset was left as it is.", row, field_name=f"absent:{type_code}", site=site)

    def _asset(self, site: Site, type_code: str, number: int, item: p.Equipment, row: SourceRow,
               source_values: dict[str, Any], *, installed_on: dt.date | None = None) -> Asset | None:
        code = f"{ASSET_PREFIX[type_code]}-{number}"
        kind = self.types[type_code]
        asset = self.assets.get((site.id, code))
        created = asset is None
        if created:
            asset = Asset(site=site, equipment_type=kind, asset_code=code, specs={})
            self.session.add(asset)
            self.assets[(site.id, code)] = asset
        elif asset.equipment_type_id != kind.id:
            self._issue(DATA_QUALITY, "asset_code_in_use", "review",
                        f"Asset {code} of this site is a different kind of equipment; the source row was not applied.",
                        row, field_name=f"asset:{code}", site=site)
            return None
        self.touched_assets.add(asset)
        changed = self._source(asset, row, source_values)
        changed |= self._set(asset, "manufacturer", item.manufacturer, row)
        changed |= self._set(asset, "model", item.model, row)
        changed |= self._set(asset, "installed_on", installed_on, row)
        if item.faulty:
            changed |= self._set(asset, "status", AssetStatus.FAULTY, row)
        for key, value in item.specs.items():
            changed |= self._set_key(asset, "specs", key, value, row)
        self.counts["assets"]["created" if created else "updated" if changed else "unchanged"] += 1
        if created:
            self.counts["assets_created_by_type"][type_code] += 1
        return asset

    def _zone_assets(self, site: Site, row: SourceRow) -> None:
        v = self.vocab
        here = lambda *fields: {row.where: row.pick(*fields)}  # noqa: E731

        if row.text("tower"):
            owner, structure = v.lookup("tower_owners", row.get("tower")), v.lookup("structure_types", row.get("tower"))
            if owner:
                self._asset(site, "tower", 1, p.Equipment(p.PRESENT, specs={"owner": owner}), row, here("tower"))
            elif structure:
                self._set(site, "structure_type", structure, row)
            else:
                self._issue(DATA_QUALITY, "tower_value_not_recognised", "review",
                            "The tower value is neither a known tower owner nor a known structure.", row,
                            field_name="tower", details={"value": row.pick("tower")}, site=site)

        rectifier = p.parse_rectifier(row.get("rectifier"), v)
        for finding in rectifier.findings:
            self._finding(finding, row, "rectifier", site)
        if rectifier.state == p.ABSENT:
            self._reported_absent(site, "rectifier", row)
        elif rectifier.state == p.PRESENT:
            modules, finding = p.parse_module_count(row.get("modules"), v)
            self._finding(finding, row, "modules", site)
            if modules is not None:
                rectifier.specs["module_count"] = modules
            self._asset(site, "rectifier", 1, rectifier, row, here("rectifier", "modules"))

        battery = p.parse_battery(row.get("batteries"), v)
        for finding in battery.findings:
            self._finding(finding, row, "batteries", site)
        if battery.state == p.ABSENT:
            self._reported_absent(site, "battery_bank", row)
        elif battery.state == p.PRESENT:
            self._asset(site, "battery_bank", 1, battery, row, here("batteries"))

        bts = p.parse_make(row.get("bts"), v, "bts_makes", "bts")
        for finding in bts.findings:
            self._finding(finding, row, "bts", site)
        if bts.state == p.PRESENT:
            self._asset(site, "bts_bbu", 1, bts, row, here("bts"))

        state, units, findings = p.parse_aircon(row.get("aircon"), v)
        for finding in findings:
            self._finding(finding, row, "aircon", site)
        if state == p.ABSENT:
            self._reported_absent(site, "hvac", row)
        for number, unit in enumerate(units, start=1):
            self._asset(site, "hvac", number, unit, row, here("aircon"))

        solar = p.parse_presence(row.get("solar"), v, "solar")
        for finding in solar.findings:
            self._finding(finding, row, "solar", site)
        if solar.state == p.PRESENT:
            self._asset(site, "solar_power_system", 1, solar, row, here("solar"))

    def _generator(self, site: Site, zone_row: SourceRow | None, generator_row: SourceRow | None) -> None:
        """A generator is supported by the zone sheet's generator column, the installation sheet, or both."""
        v = self.vocab
        item = p.parse_genset(zone_row.get("genset"), v) if zone_row is not None else p.Equipment()
        for finding in item.findings:
            self._finding(finding, zone_row, "genset", site)
        if item.state == p.ABSENT:
            self._reported_absent(site, "diesel_generator", zone_row)
            if generator_row is not None:
                self._issue(EQUIPMENT_RECONCILIATION, "generator_presence_conflict", "review",
                            "The installation sheet lists a generator for this site, but its equipment row says there "
                            "is none. No generator was loaded.", generator_row,
                            details={"equipment_row": f"{zone_row.file} / {zone_row.where}"}, site=site)
            return
        if item.state != p.PRESENT and generator_row is None:
            return
        source_values: dict[str, Any] = {}
        if zone_row is not None and zone_row.get("genset") is not None:
            source_values[zone_row.where] = zone_row.pick("genset")
        installed_on = None
        if generator_row is not None:
            source_values[generator_row.where] = generator_row.pick("date", "make")
            date = p.parse_installation_date(generator_row.get("date"))
            self._finding(date.finding, generator_row, "date", site)
            installed_on = date.installed_on
            if date.year:
                item.specs["installation_year"] = date.year
            make = v.lookup("generator_makes", generator_row.get("make")) if generator_row.text("make") else None
            if generator_row.text("make") and make is None:
                self._issue(DATA_QUALITY, "generator_value_not_recognised", "review",
                            "The generator make is not a known manufacturer.", generator_row, field_name="make",
                            details={"value": generator_row.pick("make")}, site=site)
            if make and item.manufacturer and make != item.manufacturer:
                self._issue(EQUIPMENT_RECONCILIATION, "generator_make_conflict", "review",
                            "The installation sheet and the equipment row name different generator manufacturers. "
                            "The manufacturer is left blank.", generator_row, field_name="make",
                            details={"equipment_row": f"{zone_row.file} / {zone_row.where}",
                                     "equipment_value": zone_row.pick("genset")}, site=site)
                item.manufacturer = None
            else:
                item.manufacturer = item.manufacturer or make
        item.state = p.PRESENT
        row = zone_row if zone_row is not None and zone_row.get("genset") is not None else generator_row
        self._asset(site, "diesel_generator", 1, item, row, source_values, installed_on=installed_on)

    # -------------------------------------------------------------------------------------------- after the load

    def _report_assets_no_longer_in_source(self) -> None:
        files = set(self.sources)
        for (_site_id, code), asset in self.assets.items():
            if asset not in self.touched_assets and asset.source_file in files:
                self.issues.append(Issue(
                    DATA_QUALITY, "asset_not_in_source", "review",
                    f"Asset {code} came from an earlier import and is not supported by the current source. "
                    "It was left as it is.", None, asset.site.name, f"asset:{asset.site_id}:{code}",
                    {"asset_code": code, "source": f"{asset.source_file} / {asset.source_sheet} row {asset.source_row}"},
                    asset.site))

    def _issue_key(self, issue: Issue) -> str:
        row = issue.row
        parts = [self.operator.code, issue.code, row.file if row else "", row.sheet if row else "",
                 str(row.row) if row else "", issue.field_name]
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    def _store_issues(self) -> None:
        """Add new findings, refresh known ones (keeping any decision), and close open ones no longer found."""
        s = self.session
        known = {i.issue_key: i for i in s.scalars(
            select(ImportIssue).join(ImportBatch, ImportIssue.batch_id == ImportBatch.id)
            .where(ImportBatch.operator_id == self.operator.id))}
        raised: set[str] = set()
        totals = self.counts["issues"]
        for issue in self.issues:
            key = self._issue_key(issue)
            if key in raised:
                continue
            raised.add(key)
            record = known.get(key)
            if record is None:
                record = ImportIssue(issue_key=key, batch=self.batch, status=IssueStatus.OPEN)
                s.add(record)
                totals["new"] += 1
            record.last_batch = self.batch
            record.category, record.code, record.severity = issue.category, issue.code, IssueSeverity(issue.severity)
            record.subject, record.message = (issue.subject or None), issue.message
            record.details = issue.details
            record.site = issue.site
            if issue.row is not None:
                record.source_file, record.source_sheet, record.source_row = issue.row.file, issue.row.sheet, issue.row.row
            totals["raised"] += 1
            if record.status is IssueStatus.OPEN:
                totals[f"open_{issue.severity}"] += 1
                self.counts["open_issues_by_code"][issue.code] += 1
        for key, record in known.items():
            if key not in raised and record.status is IssueStatus.OPEN:
                record.status, record.resolved_at = IssueStatus.RESOLVED, _now()
                record.resolution = f"No longer found by import batch {self.batch.id}."
                totals["closed"] += 1
