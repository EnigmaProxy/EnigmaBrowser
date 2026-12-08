// Searchable picker for EnigmaProxy locations: shows readable names, stores the API's code.
// If the list cannot be loaded, it falls back to a plain text field so the user is never blocked;
// the CLI then checks the value against the lists itself.
import { MapPin, RefreshCw, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { filterLocations, type LocationList } from "../lib/locations";
import type { Location } from "../lib/types";

interface Props {
  label: string;
  /** Singular noun for messages ("city"). */
  noun: string;
  plural: string;
  value: string;
  /** `picked` is true when the code came from the loaded list (already validated). */
  onChange: (code: string, picked: boolean) => void;
  list: LocationList;
  placeholder?: string;
  hint?: ReactNode;
  disabled?: boolean;
  /** Shown instead of the hint while disabled. */
  disabledHint?: ReactNode;
  className?: string;
}

const LIMIT = 80;

export function LocationPicker({ label, noun, plural, value, onChange, list, placeholder, hint, disabled, disabledHint, className = "" }: Props) {
  const id = useId();
  const listId = `${id}-list`;
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const items = list.items;
  const freeText = !items && !!list.error;
  const selected = useMemo(() => items?.find((l) => l.code === value) ?? null, [items, value]);
  const shownValue = selected ? selected.label : value;

  // Keep the field showing the selection whenever the user is not typing in it.
  useEffect(() => {
    if (!open) setText(shownValue);
  }, [open, shownValue]);

  const { matches, total } = useMemo(
    () => (items ? filterLocations(items, open && text !== shownValue ? text : "", LIMIT) : { matches: [] as Location[], total: 0 }),
    [items, open, text, shownValue],
  );

  useEffect(() => {
    setActive(0);
  }, [text, open]);

  useEffect(() => {
    if (!open) return;
    const el = listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    el?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  const pick = (loc: Location | null) => {
    onChange(loc ? loc.code : "", true);
    setText(loc ? loc.label : "");
    setOpen(false);
  };

  const commitTyped = () => {
    setOpen(false);
    if (freeText || !items) return;
    const typed = text.trim();
    if (!typed) {
      if (value) pick(null);
      return;
    }
    if (typed === shownValue) return;
    const { matches: m } = filterLocations(items, typed, 2);
    const exact = m.find((l) => [l.code, l.label, l.name].some((t) => t.toLowerCase() === typed.toLowerCase()));
    if (exact) pick(exact);
    else setText(shownValue); // not in the list: keep the previous choice
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (freeText) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      const n = matches.length;
      if (n) setActive((a) => (e.key === "ArrowDown" ? (a + 1) % n : (a - 1 + n) % n));
    } else if (e.key === "Enter") {
      if (open && matches[active]) {
        e.preventDefault();
        pick(matches[active]!);
      }
    } else if (e.key === "Escape") {
      if (open) {
        e.preventDefault();
        e.stopPropagation(); // close the list, not the dialog
        setOpen(false);
        setText(shownValue);
      }
    }
  };

  const status = disabled ? null
    : list.loading ? `Loading ${plural}…`
    : list.error ? null
    : items && items.length === 0 ? `No ${plural} are listed for this choice.`
    : null;

  return (
    <div className={`field ${className}`}>
      <label className="field-label" htmlFor={id}>{label}</label>
      <div className={`combo ${disabled ? "disabled" : ""}`}>
        <MapPin size={14} className="combo-icon" aria-hidden />
        <input
          ref={inputRef}
          id={id}
          className="input combo-input"
          role={freeText ? undefined : "combobox"}
          aria-expanded={freeText ? undefined : open && !!items}
          aria-controls={freeText ? undefined : listId}
          aria-autocomplete={freeText ? undefined : "list"}
          aria-activedescendant={open && matches[active] ? `${listId}-${active}` : undefined}
          autoComplete="off"
          spellCheck={false}
          maxLength={64}
          disabled={disabled}
          value={freeText ? value : text}
          placeholder={disabled ? "" : list.loading ? `Loading ${plural}…` : placeholder ?? `Any ${noun}`}
          onFocus={(e) => {
            if (freeText) return;
            e.currentTarget.select();
            setOpen(true); // the list shows as soon as it has loaded, even if that is after focusing
          }}
          onBlur={commitTyped}
          onKeyDown={onKeyDown}
          onChange={(e) => {
            if (freeText) {
              onChange(e.target.value.trim(), false);
              return;
            }
            setText(e.target.value);
            setOpen(true);
          }}
        />
        {value && !disabled && (
          <button type="button" className="combo-clear" aria-label={`Clear ${noun}`} title={`Any ${noun}`}
            onMouseDown={(e) => e.preventDefault()} onClick={() => pick(null)}>
            <X size={13} />
          </button>
        )}
        {open && items && !freeText && (
          <div className="combo-pop">
            <ul ref={listRef} id={listId} role="listbox" aria-label={plural} className="combo-list">
              {matches.map((loc, i) => (
                <li key={loc.code} id={`${listId}-${i}`} data-index={i} role="option" aria-selected={loc.code === value}
                  className={`combo-option ${i === active ? "active" : ""} ${loc.code === value ? "selected" : ""}`}
                  onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={() => pick(loc)}>
                  <span className="ellipsis">{loc.label}</span>
                  {loc.code.toLowerCase() !== loc.label.toLowerCase() && <span className="combo-code mono">{loc.code}</span>}
                </li>
              ))}
              {matches.length === 0 && <li className="combo-empty">No {noun} matches “{text.trim()}”.</li>}
            </ul>
            <div className="combo-foot">
              {total > matches.length ? `Showing ${matches.length} of ${total.toLocaleString()} — type to narrow` : `${total.toLocaleString()} ${total === 1 ? noun : plural}`}
            </div>
          </div>
        )}
      </div>
      {list.error && !disabled ? (
        <span className="field-error row" style={{ gap: 6 }}>
          <span style={{ flex: 1 }}>Could not load {plural}: {list.error}. Type a code instead; it is checked when you generate.</span>
          <button type="button" className="link-btn" onClick={list.retry}><RefreshCw size={11} /> Retry</button>
        </span>
      ) : (
        <span className="field-hint">{disabled ? disabledHint : status ?? hint}</span>
      )}
    </div>
  );
}
