// A QR code drawn as plain SVG elements (no injected markup, so the strict Content-Security-Policy
// with no inline styles is respected). The module grid comes from qrcode-generator.
import qrcode from "qrcode-generator";
import { useMemo } from "react";

export function QrCode({ value, size = 184, label }: { value: string; size?: number; label: string }) {
  const { count, path } = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(value);
    qr.make();
    const n = qr.getModuleCount();
    let d = "";
    for (let r = 0; r < n; r += 1) {
      for (let c = 0; c < n; c += 1) if (qr.isDark(r, c)) d += `M${c + 4} ${r + 4}h1v1h-1z`;
    }
    return { count: n, path: d };
  }, [value]);
  const box = count + 8;     // four modules of quiet zone on each side, as scanners expect
  return (
    <svg className="qr" width={size} height={size} viewBox={`0 0 ${box} ${box}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect width={box} height={box} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  );
}
