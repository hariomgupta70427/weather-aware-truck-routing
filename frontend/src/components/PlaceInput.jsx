import { useEffect, useRef, useState } from "react";
import { geocode } from "../lib/api.js";
import { shortLabel } from "../lib/format.js";

/**
 * Place autocomplete backed by /api/geocode (Nominatim proxy).
 * Typing invalidates the previous selection until a suggestion is picked,
 * so the coordinates sent to the backend always match what the user sees.
 */
export default function PlaceInput({ id, label, place, onPlace, placeholder }) {
  const [text, setText] = useState(place ? shortLabel(place.label) : "");
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const debounceRef = useRef(null);
  const abortRef = useRef(null);

  // Keep the input in sync when the place changes externally (swap button).
  useEffect(() => {
    if (place) setText(shortLabel(place.label));
  }, [place]);

  function handleChange(event) {
    const value = event.target.value;
    setText(value);
    onPlace(null);
    clearTimeout(debounceRef.current);
    abortRef.current?.abort();
    if (value.trim().length < 3) {
      setSuggestions([]);
      setOpen(false);
      return;
    }
    debounceRef.current = setTimeout(async () => {
      const controller = new AbortController();
      abortRef.current = controller;
      setSearching(true);
      try {
        const { results } = await geocode(value.trim(), controller.signal);
        setSuggestions(results);
        setOpen(true);
      } catch (error) {
        if (error.name !== "AbortError") {
          setSuggestions([]);
          setOpen(false);
        }
      } finally {
        setSearching(false);
      }
    }, 350);
  }

  function select(suggestion) {
    onPlace(suggestion);
    setText(shortLabel(suggestion.label));
    setOpen(false);
  }

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="place-input">
        <input
          id={id}
          type="text"
          value={text}
          placeholder={placeholder}
          autoComplete="off"
          title={place?.label ?? ""}
          onChange={handleChange}
          onFocus={() => suggestions.length && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
        />
        {searching && <span className="place-spinner" aria-hidden="true" />}
        {open && suggestions.length > 0 && (
          <ul className="suggestions">
            {suggestions.map((suggestion, index) => (
              <li key={`${suggestion.lat},${suggestion.lng},${index}`}>
                <button type="button" onMouseDown={() => select(suggestion)}>
                  <strong>{shortLabel(suggestion.label)}</strong>
                  <span>{suggestion.label}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {!place && text.trim().length >= 3 && !searching && (
        <p className="field-hint">Pick a suggestion so we get exact coordinates.</p>
      )}
    </div>
  );
}
