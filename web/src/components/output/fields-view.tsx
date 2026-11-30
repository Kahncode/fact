import { CopyBox } from "@/components/ui/copy-button";
import { Segmented } from "@/components/ui/segmented";

// Structured data shown two ways, as the Answer card and a step's Inputs do: Fields (each key over its value: text as
// text, a list of strings as a list, an object of plain values as nested fields, anything else as JSON) or the JSON.

export type FieldsView = "fields" | "json";

const FIELD_VIEWS = [
  { id: "fields", label: "Fields" },
  { id: "json", label: "JSON" },
] as const;

/** The Fields | JSON switch; `label` names the group. */
export function FieldsSwitch({
  label,
  value,
  onChange,
  className,
}: {
  label: string;
  value: FieldsView;
  onChange: (value: FieldsView) => void;
  className?: string;
}) {
  return (
    <Segmented
      label={label}
      segments={FIELD_VIEWS}
      value={value}
      onChange={onChange}
      {...(className === undefined ? {} : { className })}
    />
  );
}

export function JsonBlock({ value, label = "Copy JSON" }: { value: unknown; label?: string }) {
  const json = JSON.stringify(value, null, 2);
  return (
    <CopyBox text={json} label={label} className="rounded-md bg-paper-sunken">
      <pre className="max-h-[60vh] overflow-auto p-2 font-mono text-xs break-words whitespace-pre-wrap">
        {json}
      </pre>
    </CopyBox>
  );
}

function isPlain(value: unknown): value is string | number | boolean | null {
  return value === null || ["string", "number", "boolean"].includes(typeof value);
}

function isFlatObject(value: unknown): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.values(value).every(isPlain)
  );
}

function Value({ value }: { value: unknown }) {
  if (typeof value === "string")
    return <p className="reading break-words whitespace-pre-wrap">{value}</p>;
  if (typeof value === "number" || typeof value === "boolean")
    return <p className="font-mono text-xs">{String(value)}</p>;
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
    if (value.length === 0) return <p className="text-muted-foreground">None</p>;
    return (
      <ul className="list-disc pl-5">
        {value.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    );
  }
  if (isFlatObject(value))
    return (
      <div className="border-l-2 pl-3">
        <FieldList fields={Object.entries(value)} />
      </div>
    );
  return <JsonBlock value={value} />;
}

export function FieldList({ fields }: { fields: [string, unknown][] }) {
  return (
    <dl className="flex flex-col gap-2">
      {fields.map(([key, value]) => (
        <div key={key}>
          <dt className="text-xs text-muted-foreground">{key}</dt>
          <dd>
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}
