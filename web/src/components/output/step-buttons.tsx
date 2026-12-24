import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

/** Previous and next, a thumb's size: through the errors, or a search's matches, on a narrow window. */
export function StepButtons({ what, onStep }: { what: string; onStep: (by: number) => void }) {
  return ([-1, 1] as const).map((by) => (
    <Button
      key={by}
      variant="secondary"
      size="icon"
      className="size-11"
      aria-label={`${by < 0 ? "Previous" : "Next"} ${what}`}
      onClick={() => {
        onStep(by);
      }}
    >
      <Icon name={by < 0 ? "previous" : "next"} />
    </Button>
  ));
}
