/** Reports the pointer or focus entering and leaving. */
export function hoverProps(onHover: (hovered: boolean) => void) {
  const enter = () => {
    onHover(true);
  };
  const leave = () => {
    onHover(false);
  };
  return { onPointerEnter: enter, onPointerLeave: leave, onFocus: enter, onBlur: leave };
}
