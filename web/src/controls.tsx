import {useEffect, useRef, type ReactNode} from "react";
import type {Field, Scalar} from "./types";

const paths = {
  down: "m6 9 6 6 6-6",
  up: "m6 15 6-6 6 6",
  left: "m15 6-6 6 6 6",
  right: "m9 6 6 6-6 6",
  plus: "M12 5v14M5 12h14",
  send: "M12 19V5m-7 7 7-7 7 7",
  stop: "M7 7h10v10H7z",
  history: "M3 12a9 9 0 1 0 2.6-6.4M3 4v5h5m4-1v4l3 2",
  bell: "M18 15.5V10a6 6 0 1 0-12 0v5.5L4.5 18h15zM10 21a2 2 0 0 0 4 0",
  mail: "M5 4.5h14A2.5 2.5 0 0 1 21.5 7v10a2.5 2.5 0 0 1-2.5 2.5H5A2.5 2.5 0 0 1 2.5 17V7A2.5 2.5 0 0 1 5 4.5zM3 6.5 12 13l9-6.5",
  engine: "M8 6h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zm2 4h4v4h-4zm2-7.5V6m0 12v3.5M2.5 12H6m12 0h3.5",
  close: "m6 6 12 12M18 6 6 18",
};

export function Icon({name, size = 15}: {name: keyof typeof paths; size?: number}) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill={name === "stop" ? "currentColor" : "none"}
    stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>;
}

export function localTime(value: string) {
  const time = new Date(value);
  if (!Number.isFinite(time.getTime())) return "";
  const pad = (number: number) => String(number).padStart(2, "0");
  return [time.getFullYear(), pad(time.getMonth() + 1), pad(time.getDate())].join("-")
    + " " + [time.getHours(), time.getMinutes(), time.getSeconds()].map(pad).join(":");
}

export function InputField({name, spec, value, onChange, multiline = false}: {
  name: string; spec: Field; value: Scalar | undefined; onChange: (value: Scalar) => void; multiline?: boolean;
}) {
  const label = spec.title ?? name;
  const change = (raw: string) => onChange(raw);
  if (spec.enum) {
    const selected = spec.enum.findIndex((entry) => entry === value);
    return <label>{label}<select value={selected} onChange={(event) => {
      const entry = spec.enum?.[Number(event.target.value)];
      if (entry !== undefined) onChange(entry);
    }}>
      {selected < 0 && <option value={-1} disabled>请选择</option>}
      {spec.enum.map((entry, index) => <option value={index} key={index}>{String(entry)}</option>)}
    </select></label>;
  }
  if (spec.type === "boolean") {
    return <label className="check"><input type="checkbox" checked={value === true}
      onChange={(event) => onChange(event.target.checked)}/>{label}</label>;
  }
  if (multiline && spec.type === "string") {
    return <label>{label}<textarea value={String(value ?? "")} maxLength={spec.maxLength}
      onChange={(event) => change(event.target.value)}/></label>;
  }
  const numeric = spec.type === "integer" || spec.type === "number";
  return <label>{label}<input type={numeric ? "number" : "text"} value={String(value ?? "")}
    min={spec.minimum} max={spec.maximum} maxLength={spec.maxLength}
    step={spec.type === "number" ? "any" : undefined}
    onChange={(event) => {
      const raw = event.target.value;
      if (!numeric) change(raw);
      else if (raw !== "") onChange(event.target.valueAsNumber);
    }}/></label>;
}

export function Modal({title, close, children}: {title: string; close: () => void; children: ReactNode}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    node.showModal();
    return () => node.close();
  }, []);
  return <dialog ref={ref} className="modal-box workagent-dialog" aria-label={title}
    onCancel={(event) => { event.preventDefault(); close(); }}
    onClick={(event) => { if (event.target === event.currentTarget) close(); }}>
    <div className="dialog-content">
      <h2>{title}</h2>
      {children}
    </div>
  </dialog>;
}
