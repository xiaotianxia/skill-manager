import { layoutPile, type PileInput } from '../../domain/rockpile';

self.onmessage = ({ data }: MessageEvent<{ inputs: PileInput[]; aspect?: number }>) => {
  const width = 400;
  const { inputs, aspect } = data;
  let pile = layoutPile(inputs, width);
  if (aspect && pile.height > 0) {
    const target = width * aspect * 0.97;
    let scale = 1;
    for (let pass = 0; pass < 2; pass++) {
      const next = Math.min(2.4, Math.max(0.6, scale * Math.sqrt(target / pile.height)));
      if (Math.abs(next - scale) < 0.03) break;
      scale = next;
      pile = layoutPile(inputs.map((item) => ({ ...item, r: item.r * scale })), width);
    }
  }
  self.postMessage(pile);
};
