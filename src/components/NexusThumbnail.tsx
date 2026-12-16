import { FC, useEffect, useState } from "react";
import { apiGetNexusThumbnailDataUri } from "../api";

const frontendThumbCache = new Map<string, string>();

interface Props {
  url?: string | null;
  alt: string;
  width?: number;
  height?: number;
}

export const NexusThumbnail: FC<Props> = ({ url, alt, width = 136, height = 76 }) => {
  const cleanUrl = (url || "").trim();
  const [dataUri, setDataUri] = useState<string | null>(
    cleanUrl ? frontendThumbCache.get(cleanUrl) ?? null : null
  );

  useEffect(() => {
    let cancelled = false;
    if (!cleanUrl) {
      setDataUri(null);
      return;
    }

    const cached = frontendThumbCache.get(cleanUrl);
    if (cached) {
      setDataUri(cached);
      return;
    }

    setDataUri(null);
    void apiGetNexusThumbnailDataUri(cleanUrl)
      .then((uri) => {
        if (!cancelled && uri) {
          frontendThumbCache.set(cleanUrl, uri);
          setDataUri(uri);
        }
      })
      .catch(() => {
        // Leave sleek dark placeholder on network error
      });

    return () => {
      cancelled = true;
    };
  }, [cleanUrl]);

  return (
    <div
      style={{
        width: `${width}px`,
        height: `${height}px`,
        minWidth: `${width}px`,
        borderRadius: "8px",
        overflow: "hidden",
        background: "#0e141b",
        border: "1px solid rgba(255, 255, 255, 0.08)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
      }}
    >
      {dataUri ? (
        <img
          src={dataUri}
          alt={alt}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
            display: "block",
          }}
        />
      ) : (
        <div
          style={{
            fontSize: "11px",
            fontWeight: 700,
            letterSpacing: "0.06em",
            color: "#3d566e",
            textTransform: "uppercase",
          }}
        >
          {cleanUrl ? "..." : "MOD"}
        </div>
      )}
    </div>
  );
};
