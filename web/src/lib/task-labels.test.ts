import { expect, test } from "vitest";

import {
  isHumanTask,
  isMarkedPlanned,
  isMarkedReady,
  otherLabels,
  shownType,
} from "@/lib/task-labels";

test.each([(label: string) => label, (label: string) => label.toUpperCase()])(
  "what a task's labels mean never depends on their case",
  (written) => {
    const task = (...labels: string[]) => ({ type: "feature", labels: labels.map(written) });

    expect(isMarkedReady(task("fact:ready"))).toBe(true);
    expect(isMarkedReady(task("fact:planned"))).toBe(false);
    expect(isMarkedReady(task("fact:ready", "type:human"))).toBe(false); // only a person does it
    expect(isMarkedPlanned(task("fact:planned"))).toBe(true);
    expect(isHumanTask(task("type:human"))).toBe(true);
    expect(shownType(task("type:human"))).toBe("human");
    const said = ["fact:ready", "fact:planned", "fact:idea", "fact:needs-human", "type:bug"];
    const others = ["type:epic", "fact:factory-staging", "ui"].map(written);
    expect(otherLabels([...said.map(written), written("priority:low"), ...others])).toEqual(others);
  },
);
