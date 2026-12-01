// A StatsBomb pitch (120 x 80, attacking left to right) as SVG.

export const PITCH_W = 120;
export const PITCH_H = 80;

export function PitchLines() {
  const stripes = Array.from({ length: 12 }, (_, i) => i);
  return (
    <g>
      <rect x={0} y={0} width={PITCH_W} height={PITCH_H} fill="var(--grass)" />
      {stripes.map((i) => (
        <rect key={i} x={i * 10} y={0} width={10} height={PITCH_H} fill={i % 2 ? "var(--grass-alt)" : "transparent"} />
      ))}
      <g fill="none" stroke="var(--line-pitch)" strokeWidth={0.4}>
        <rect x={0} y={0} width={PITCH_W} height={PITCH_H} />
        <line x1={60} y1={0} x2={60} y2={PITCH_H} />
        <circle cx={60} cy={40} r={10} />
        <rect x={0} y={18} width={18} height={44} />
        <rect x={102} y={18} width={18} height={44} />
        <rect x={0} y={30} width={6} height={20} />
        <rect x={114} y={30} width={6} height={20} />
        <path d="M 18 32.7 A 10 10 0 0 1 18 47.3" />
        <path d="M 102 32.7 A 10 10 0 0 0 102 47.3" />
        <rect x={-2} y={36} width={2} height={8} />
        <rect x={120} y={36} width={2} height={8} />
      </g>
      <g fill="var(--line-pitch)">
        <circle cx={60} cy={40} r={0.5} />
        <circle cx={12} cy={40} r={0.4} />
        <circle cx={108} cy={40} r={0.4} />
      </g>
    </g>
  );
}
