import React, { useMemo, useState } from "react";

interface JsonViewProps {
  value: unknown;
  label?: string;
  defaultExpanded?: boolean;
}

const MAX_COLLAPSED_STR = 320;
const MAX_ARRAY_PREVIEW = 40;

interface JsonNodeProps {
  name?: string;
  value: unknown;
  depth: number;
}

const JsonNode: React.FC<JsonNodeProps> = ({ name, value, depth }) => {
  const [open, setOpen] = useState<boolean>(depth < 2);
  const [showFullStr, setShowFullStr] = useState<boolean>(false);
  const [showAllItems, setShowAllItems] = useState<boolean>(false);

  if (value === null || value === undefined) {
    return (
      <div className="json-line">
        {name !== undefined && <span className="json-key">"{name}": </span>}
        <span className="json-null">null</span>
      </div>
    );
  }

  if (typeof value === "boolean" || typeof value === "number") {
    return (
      <div className="json-line">
        {name !== undefined && <span className="json-key">"{name}": </span>}
        <span className="json-prim">{String(value)}</span>
      </div>
    );
  }

  if (typeof value === "string") {
    const isLong = value.length > MAX_COLLAPSED_STR;
    const displayed = isLong && !showFullStr ? `${value.slice(0, MAX_COLLAPSED_STR)}…` : value;
    const multiline = displayed.includes("\n");
    return (
      <div className="json-line">
        {name !== undefined && <span className="json-key">"{name}": </span>}
        {multiline ? (
          <pre className="json-pre">{displayed}</pre>
        ) : (
          <span className="json-str">"{displayed}"</span>
        )}
        {isLong && (
          <button
            type="button"
            className="json-more-btn"
            onClick={() => setShowFullStr((p) => !p)}
          >
            {showFullStr ? "Show less" : `Show more (${value.length.toLocaleString()} chars)`}
          </button>
        )}
      </div>
    );
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return (
        <div className="json-line">
          {name !== undefined && <span className="json-key">"{name}": </span>}
          <span className="json-punct">[]</span>
        </div>
      );
    }
    const visible = showAllItems ? value : value.slice(0, MAX_ARRAY_PREVIEW);
    return (
      <div className="json-branch">
        <button type="button" className="json-toggle" onClick={() => setOpen((p) => !p)}>
          <span className="json-caret">{open ? "▾" : "▸"}</span>
          {name !== undefined && <span className="json-key">"{name}": </span>}
          <span className="json-punct">[{value.length}]</span>
        </button>
        {open && (
          <div className="json-children">
            {visible.map((item, i) => (
              <JsonNode key={i} name={String(i)} value={item} depth={depth + 1} />
            ))}
            {value.length > MAX_ARRAY_PREVIEW && !showAllItems && (
              <button
                type="button"
                className="json-more-btn"
                onClick={() => setShowAllItems(true)}
              >
                Show remaining {value.length - MAX_ARRAY_PREVIEW} items
              </button>
            )}
          </div>
        )}
      </div>
    );
  }

  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) {
      return (
        <div className="json-line">
          {name !== undefined && <span className="json-key">"{name}": </span>}
          <span className="json-punct">{"{}"}</span>
        </div>
      );
    }
    return (
      <div className="json-branch">
        <button type="button" className="json-toggle" onClick={() => setOpen((p) => !p)}>
          <span className="json-caret">{open ? "▾" : "▸"}</span>
          {name !== undefined && <span className="json-key">"{name}": </span>}
          <span className="json-punct">{`{${entries.length}}`}</span>
        </button>
        {open && (
          <div className="json-children">
            {entries.map(([k, v]) => (
              <JsonNode key={k} name={k} value={v} depth={depth + 1} />
            ))}
          </div>
        )}
      </div>
    );
  }

  return <span className="json-str">{String(value)}</span>;
};

export const JsonView: React.FC<JsonViewProps> = ({ value, label, defaultExpanded = true }) => {
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [showFullRaw, setShowFullRaw] = useState(false);

  const rawText = useMemo(() => {
    if (value === null || value === undefined) return "null";
    if (typeof value === "string") return value;
    try {
      return JSON.stringify(value, null, 2);
    } catch {
      return String(value);
    }
  }, [value]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(rawText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard unavailable
    }
  };

  return (
    <div className="json-view">
      {label && (
        <div className="json-header">
          <button
            type="button"
            className="json-collapse-hdr"
            onClick={() => setExpanded((p) => !p)}
          >
            <span>{expanded ? "▾" : "▸"}</span>
            <span>{label}</span>
          </button>
          <button type="button" className="btn btn-ghost btn-xs" onClick={() => void handleCopy()}>
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      )}
      {expanded && (
        <div className="json-body mono">
          {typeof value === "string" ? (
            <>
              <pre className="json-pre">
                {value.length > 600 && !showFullRaw ? `${value.slice(0, 600)}…` : value}
              </pre>
              {value.length > 600 && (
                <button
                  type="button"
                  className="json-more-btn"
                  onClick={() => setShowFullRaw((p) => !p)}
                >
                  {showFullRaw ? "Show less" : `Show more (${value.length.toLocaleString()} chars)`}
                </button>
              )}
            </>
          ) : (
            <JsonNode value={value} depth={0} />
          )}
        </div>
      )}
    </div>
  );
};
