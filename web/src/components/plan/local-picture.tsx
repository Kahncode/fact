import { useCallback } from "react";

/** A picture drawn from the person's own copy, before the API serves it; its address lives as long as it shows. */
export function LocalPicture({
  file,
  alt,
  className,
}: {
  file: Blob;
  alt: string;
  className?: string;
}) {
  const draw = useCallback(
    (image: HTMLImageElement) => {
      const address = URL.createObjectURL(file);
      image.src = address;
      return () => {
        URL.revokeObjectURL(address);
      };
    },
    [file],
  );
  return <img ref={draw} alt={alt} className={className} />;
}
