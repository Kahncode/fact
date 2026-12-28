import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Radio } from "@/components/ui/checkbox";
import { FieldHelp } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { nextSetup, withoutSetup, type Setup, type Setups } from "@/lib/comparison-setups";
import { DEFAULT_ARM } from "@/lib/improve";
import { poolName } from "@/lib/runners";

// New comparison's setups (docs/spec/benchmarks.md, Comparisons): a row each with its variant, its pool (not shown in a
// project with one), whether it is the reference, and Remove; then Add setup.

function SetupRow({
  setup,
  number,
  variants,
  pools,
  isReference,
  removable,
  onChange,
  onReference,
  onRemove,
}: {
  setup: Setup;
  number: number;
  variants: readonly string[];
  pools: readonly string[];
  isReference: boolean;
  removable: boolean;
  onChange: (setup: Setup) => void;
  onReference: () => void;
  onRemove: () => void;
}) {
  const nth = String(number);
  return (
    <li className="flex min-h-10 flex-wrap items-center gap-x-3 gap-y-2">
      <Writes>
        {(readOnly) => (
          <Select
            size="default"
            className="w-38"
            aria-label={`Variant of setup ${nth}`}
            value={setup.variant}
            disabled={readOnly}
            onChange={(event) => {
              onChange({ ...setup, variant: event.target.value });
            }}
          >
            {[DEFAULT_ARM, ...variants].map((variant) => (
              <option key={variant} value={variant}>
                {variant}
              </option>
            ))}
          </Select>
        )}
      </Writes>
      {pools.length > 1 && (
        <>
          <span className="text-sm text-muted-foreground">on</span>
          <Writes>
            {(readOnly) => (
              <Select
                size="default"
                className="w-32"
                aria-label={`Runner pool of setup ${nth}`}
                value={setup.pool}
                disabled={readOnly}
                onChange={(event) => {
                  onChange({ ...setup, pool: event.target.value });
                }}
              >
                {pools.map((pool) => (
                  <option key={pool} value={pool}>
                    {poolName(pool)}
                  </option>
                ))}
              </Select>
            )}
          </Writes>
        </>
      )}
      <Writes>
        {(readOnly) => (
          <Radio
            name="reference"
            aria-label={`Reference: setup ${nth}`}
            checked={isReference}
            disabled={readOnly}
            onChange={onReference}
          >
            Reference
          </Radio>
        )}
      </Writes>
      <Button
        writes
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label={`Remove setup ${nth}`}
        disabled={!removable}
        onClick={onRemove}
      >
        <Icon name="close" />
      </Button>
    </li>
  );
}

export function FormSetups({
  variants,
  pools,
  setups,
  onChange,
}: {
  /** The experiment's; none when pools alone are compared. */
  variants: readonly string[];
  /** The project's, by priority. */
  pools: readonly string[];
  setups: Setups;
  onChange: (setups: Setups) => void;
}) {
  const { rows, reference } = setups;
  const next = nextSetup(setups, variants, pools);
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="mb-1 text-xs font-medium text-muted-foreground">Setups</legend>
      <ul className="flex flex-col gap-2">
        {rows.map((setup, index) => (
          <SetupRow
            key={index}
            setup={setup}
            number={index + 1}
            variants={variants}
            pools={pools}
            isReference={index === reference}
            removable={rows.length > 2}
            onChange={(changed) => {
              onChange({ ...setups, rows: rows.with(index, changed) });
            }}
            onReference={() => {
              onChange({ ...setups, reference: index });
            }}
            onRemove={() => {
              onChange(withoutSetup(setups, index));
            }}
          />
        ))}
      </ul>
      <Button
        writes
        type="button"
        variant="secondary"
        size="sm"
        className="self-start"
        disabled={next === undefined}
        onClick={() => {
          if (next) onChange({ ...setups, rows: [...rows, next] });
        }}
      >
        <Icon name="add" />
        Add setup
      </Button>
      <FieldHelp>The others are compared with the reference.</FieldHelp>
    </fieldset>
  );
}
