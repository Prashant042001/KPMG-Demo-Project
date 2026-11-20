import React, { useEffect, useRef, useState } from "react";
import { FileImage, Loader2 } from "lucide-react";
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

// pdf.js renders PDFs in-app, so invoices look the same in every browser and always fit the frame
// (browser PDF plug-ins ignore sizing hints inconsistently). Everything stays in the browser.
pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

// Many invoices use non-embedded standard fonts (Helvetica, Times...). pdf.js needs its font data for those;
// it is bundled from the installed package and served with the app, never fetched from a CDN.
const FONT_FILES = import.meta.glob("/node_modules/pdfjs-dist/standard_fonts/*", { query: "?url", import: "default", eager: true });
const FONT_URL = Object.fromEntries(Object.entries(FONT_FILES).map(([path, url]) => [path.split("/").pop(), url]));

class BundledStandardFontDataFactory {
  async fetch({ filename }) {
    const url = FONT_URL[filename];
    if (!url) throw new Error(`Standard font data not bundled: ${filename}`);
    return new Uint8Array(await (await fetch(url)).arrayBuffer());
  }
}

const MAX_PAGES = 20;
const isPdf = (name) => /\.pdf$/i.test(name);
const isTiff = (name) => /\.tiff?$/i.test(name);
const isImage = (name) => /\.(png|jpe?g|bmp|webp|gif)$/i.test(name);

function useWidth(ref) {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
  return width;
}

function PdfPages({ file, width }) {
  const host = useRef(null);
  const [doc, setDoc] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let task = null;
    let live = true;
    setDoc(null);
    setError("");
    file.arrayBuffer().then((buf) => {
      if (!live) return;
      task = pdfjs.getDocument({
        data: new Uint8Array(buf),
        // Fonts are fetched on the main thread through the bundled factory (the URL is only a marker).
        standardFontDataUrl: "bundled/",
        useWorkerFetch: false,
        useSystemFonts: false, // system substitutes vary by machine; bundled fonts render identically everywhere
        StandardFontDataFactory: BundledStandardFontDataFactory,
        isEvalSupported: false
      });
      return task.promise.then((d) => live && setDoc(d));
    }).catch(() => live && setError("This PDF could not be displayed. Use Download to open it."));
    return () => { live = false; task?.destroy(); };
  }, [file]);

  useEffect(() => {
    if (!doc || !width || !host.current) return undefined;
    let cancelled = false;
    const renders = [];
    host.current.innerHTML = "";
    (async () => {
      const ratio = window.devicePixelRatio || 1;
      for (let n = 1; n <= Math.min(doc.numPages, MAX_PAGES) && !cancelled; n += 1) {
        const page = await doc.getPage(n);
        const base = page.getViewport({ scale: 1 });
        const vp = page.getViewport({ scale: width / base.width });
        const canvas = document.createElement("canvas");
        canvas.width = Math.floor(vp.width * ratio);
        canvas.height = Math.floor(vp.height * ratio);
        canvas.style.width = `${Math.floor(vp.width)}px`;
        canvas.setAttribute("aria-label", `Page ${n}`);
        if (cancelled) return;
        host.current.appendChild(canvas);
        const job = page.render({ canvasContext: canvas.getContext("2d"), viewport: vp, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null });
        renders.push(job);
        await job.promise.catch(() => {});
      }
    })();
    return () => { cancelled = true; renders.forEach((r) => r.cancel()); };
  }, [doc, width]);

  if (error) return <div className="inv-doc-empty"><FileImage size={26} /><span>{error}</span></div>;
  return (
    <>
      {!doc && <div className="inv-doc-empty"><Loader2 size={20} className="spin" /><span>Loading document…</span></div>}
      <div ref={host} className="doc-pages" />
      {doc && doc.numPages > MAX_PAGES && <p className="bench-note doc-more">Showing the first {MAX_PAGES} of {doc.numPages} pages.</p>}
    </>
  );
}

// Browsers cannot display TIFF, the usual format of scanned invoices, so pages are decoded here
// (CCITT fax G3/G4, LZW, PackBits, Deflate and JPEG compression; multi-page; 1-bit to 16-bit).
const rational = (v) => (Array.isArray(v) ? (v.length > 1 && v[1] ? v[0] / v[1] : v[0]) : 0);

function TiffPages({ file, width }) {
  const host = useRef(null);
  const [state, setState] = useState({ pages: null, total: 0, error: "" });

  useEffect(() => {
    let live = true;
    setState({ pages: null, total: 0, error: "" });
    Promise.all([file.arrayBuffer(), import("utif")]).then(([buf, mod]) => {
      if (!live) return;
      const UTIF = mod.default || mod;
      // Full-resolution pages only: skip thumbnails and reduced-resolution copies (NewSubfileType bit 0).
      const ifds = UTIF.decode(buf).filter((ifd) => ifd.t256 && !((ifd.t254?.[0] ?? 0) & 1));
      const pages = ifds.slice(0, MAX_PAGES).map((ifd) => {
        UTIF.decodeImage(buf, ifd);
        const rgba = UTIF.toRGBA8(ifd);
        const xres = rational(ifd.t282), yres = rational(ifd.t283);
        // Fax scans often have non-square pixels (e.g. 204 x 98 dpi); stretch them back to true proportions.
        const aspect = (ifd.height / ifd.width) * (xres > 0 && yres > 0 ? xres / yres : 1);
        return { w: ifd.width, h: ifd.height, rgba, aspect };
      });
      if (!pages.length) throw new Error("no pages");
      setState({ pages, total: ifds.length, error: "" });
    }).catch(() => live && setState({ pages: null, total: 0, error: "This TIFF could not be displayed. Use Download to open it." }));
    return () => { live = false; };
  }, [file]);

  useEffect(() => {
    if (!state.pages || !width || !host.current) return;
    host.current.innerHTML = "";
    state.pages.forEach((p, i) => {
      const canvas = document.createElement("canvas");
      canvas.width = p.w;
      canvas.height = p.h;
      canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(p.rgba.buffer, p.rgba.byteOffset, p.w * p.h * 4), p.w, p.h), 0, 0);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${Math.round(width * p.aspect)}px`;
      canvas.setAttribute("aria-label", `Page ${i + 1}`);
      host.current.appendChild(canvas);
    });
  }, [state.pages, width]);

  if (state.error) return <div className="inv-doc-empty"><FileImage size={26} /><span>{state.error}</span></div>;
  return (
    <>
      {!state.pages && <div className="inv-doc-empty"><Loader2 size={20} className="spin" /><span>Loading document…</span></div>}
      <div ref={host} className="doc-pages" />
      {state.total > MAX_PAGES && <p className="bench-note doc-more">Showing the first {MAX_PAGES} of {state.total} pages.</p>}
    </>
  );
}

function ImagePage({ file }) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return url ? <div className="doc-pages"><img src={url} alt={file.name} /></div> : null;
}

// Pages of an invoice document, fitted to the container width. `file` is a browser File.
export default function DocumentPages({ file, padding = 32 }) {
  const box = useRef(null);
  const width = useWidth(box);
  let body;
  if (!file) body = <div className="inv-doc-empty"><FileImage size={26} /><span>The document is available only in the session that uploaded it.</span></div>;
  else if (isPdf(file.name)) body = width ? <PdfPages file={file} width={Math.max(200, width - padding)} /> : null;
  else if (isTiff(file.name)) body = width ? <TiffPages file={file} width={Math.max(200, width - padding)} /> : null;
  else if (isImage(file.name)) body = <ImagePage file={file} />;
  else body = <div className="inv-doc-empty"><FileImage size={26} /><span>This file type cannot be shown in the browser. Use Download to open it.</span></div>;
  return <div ref={box} className="doc-view" style={{ "--doc-pad": `${padding / 2}px` }}>{body}</div>;
}
