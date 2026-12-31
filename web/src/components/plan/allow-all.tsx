import { useAllowAll } from "@/api/chat-request-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// Allow all actions (docs/spec/chat-access.md, When it asks): the person's own switch for this chat, the first row of
// the composer's `⋯`, and what the composer says under its bar while it is on.

export function AllowAllSwitch({ runId, on }: { runId: string; on: boolean }) {
  const turn = useAllowAll(runId);
  const narrow = useNarrow();
  return (
    <>
      <Writes className="flex w-full flex-col">
        {(readOnly) => (
          <Switch
            className={cn(
              "w-full rounded-md hover:bg-accent",
              narrow ? "min-h-11 px-3" : "min-h-8 px-2",
            )}
            checked={turn.isPending ? turn.variables : on}
            disabled={readOnly || turn.isPending}
            onChange={(event) => {
              turn.mutate(event.target.checked);
            }}
          >
            <span className={cn("flex items-center", narrow ? "gap-3" : "gap-2")}>
              <Icon name="approve" />
              Allow all actions
            </span>
          </Switch>
        )}
      </Writes>
      <OutsideSheet>
        <ActionError error={turn.error} what="change Allow all actions" className="basis-full" />
      </OutsideSheet>
    </>
  );
}

export function AllowAllOn({ runId }: { runId: string }) {
  const turn = useAllowAll(runId);
  return (
    <>
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Icon name="approve" />
        <span role="status">Allow all actions is on in this chat</span>
        <span className="ml-auto">
          <Button
            writes
            type="button"
            variant="link"
            size="sm"
            pending={turn.isPending}
            onClick={() => {
              turn.mutate(false);
            }}
          >
            Turn off
          </Button>
        </span>
      </div>
      <ActionError error={turn.error} what="turn off Allow all actions" />
    </>
  );
}
