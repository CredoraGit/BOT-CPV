interface Size {
  width: number;
  height: number;
  /** Room above and below the line. */
  pad: number;
  /** The number at the top. Without it, the highest number. */
  max?: number;
}

/** A line through all numbers, as the path of an SVG. One number becomes a flat line. */
export function linePath(values: number[], { width, height, pad, max = Math.max(1, ...values) }: Size): string {
  const points = values.length === 1 ? [values[0]!, values[0]!] : values;
  return points
    .map((value, index) => {
      const x = (index * width) / (points.length - 1);
      const y = height - pad - (value / max) * (height - 2 * pad);
      return `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(' ');
}
