import sharp from 'sharp'
import { readFileSync } from 'node:fs'

// The PNGs are rendered straight from public/icon.svg, so the favicon and the
// home-screen icons can never drift apart. Full-bleed square: the OS applies
// its own corner mask, and the house sits inside the maskable safe zone.
const svg = readFileSync('public/icon.svg')

for (const size of [192, 512]) {
  await sharp(svg, { density: Math.ceil((72 * size) / 192) })
    .resize(size, size)
    .png()
    .toFile(`public/icon-${size}.png`)
  console.log(`icon-${size}.png written`)
}
