/**
 * Generate build/icon.ico — a 256×256 app tile, drawn in code.
 *
 * Written by hand rather than pulled from a package: an icon is a few
 * rectangles, and this keeps the build free of an image toolchain. The format
 * is the classic one (a 32-bit BMP inside an ICO), which every Windows shell
 * and electron-builder read without argument.
 */

const fs = require('fs');
const path = require('path');

const SIZE = 256;
const OUT = path.join(__dirname, '..', 'build', 'icon.ico');

// Straight from the app's own palette in styles.css.
const BG = [0x0d, 0x11, 0x17];
const BORDER = [0x1e, 0x26, 0x2f];
const UP = [0x0e, 0xcb, 0x81];
const DOWN = [0xf6, 0x46, 0x5d];

/** RGBA, top-down. */
const px = Buffer.alloc(SIZE * SIZE * 4);

function set(x, y, [r, g, b], a = 255) {
  if (x < 0 || y < 0 || x >= SIZE || y >= SIZE) return;
  const i = (y * SIZE + x) * 4;
  px[i] = r;
  px[i + 1] = g;
  px[i + 2] = b;
  px[i + 3] = a;
}

function rect(x, y, w, h, colour) {
  for (let j = y; j < y + h; j += 1) for (let i = x; i < x + w; i += 1) set(i, j, colour);
}

/** Filled rounded rectangle; corners outside the radius stay transparent. */
function roundedRect(x, y, w, h, radius, colour) {
  const corners = [
    [x + radius, y + radius],
    [x + w - radius - 1, y + radius],
    [x + radius, y + h - radius - 1],
    [x + w - radius - 1, y + h - radius - 1],
  ];

  for (let j = y; j < y + h; j += 1) {
    for (let i = x; i < x + w; i += 1) {
      const nearX = i < x + radius ? 0 : i > x + w - radius - 1 ? 1 : -1;
      const nearY = j < y + radius ? 0 : j > y + h - radius - 1 ? 1 : -1;

      if (nearX >= 0 && nearY >= 0) {
        const [cx, cy] = corners[nearY * 2 + nearX];
        const d = Math.hypot(i - cx, j - cy);
        if (d > radius) continue;
        // Feather the last pixel of the arc so the corner is not stair-stepped.
        if (d > radius - 1) {
          set(i, j, colour, Math.round(255 * (radius - d)));
          continue;
        }
      }
      set(i, j, colour);
    }
  }
}

/** A candle: wick behind, body in front. */
function candle(x, bodyTop, bodyBottom, wickTop, wickBottom, colour) {
  const width = 22;
  rect(x + (width - 4) / 2, wickTop, 4, wickBottom - wickTop, colour);
  rect(x, bodyTop, width, bodyBottom - bodyTop, colour);
}

// Tile: border first, then the face inset by two pixels.
roundedRect(0, 0, SIZE, SIZE, 52, BORDER);
roundedRect(2, 2, SIZE - 4, SIZE - 4, 50, BG);

// Four candles, up-up-back-up.
const START = 57;
const STEP = 40;
candle(START + STEP * 0, 130, 180, 112, 196, UP);
candle(START + STEP * 1, 100, 150, 84, 168, UP);
candle(START + STEP * 2, 118, 164, 100, 182, DOWN);
candle(START + STEP * 3, 66, 126, 52, 146, UP);

/* ---- encode: ICONDIR + ICONDIRENTRY + BITMAPINFOHEADER + XOR + AND ---- */

const xor = Buffer.alloc(SIZE * SIZE * 4);
for (let y = 0; y < SIZE; y += 1) {
  for (let x = 0; x < SIZE; x += 1) {
    const from = (y * SIZE + x) * 4;
    // BMP rows run bottom-up and store BGRA.
    const to = ((SIZE - 1 - y) * SIZE + x) * 4;
    xor[to] = px[from + 2];
    xor[to + 1] = px[from + 1];
    xor[to + 2] = px[from];
    xor[to + 3] = px[from + 3];
  }
}

// 1bpp AND mask, rows padded to 4 bytes. Zero means "use the alpha channel".
const mask = Buffer.alloc((SIZE / 8) * SIZE);

const header = Buffer.alloc(40);
header.writeUInt32LE(40, 0); // biSize
header.writeInt32LE(SIZE, 4); // biWidth
header.writeInt32LE(SIZE * 2, 8); // biHeight — XOR and AND stacked
header.writeUInt16LE(1, 12); // biPlanes
header.writeUInt16LE(32, 14); // biBitCount
header.writeUInt32LE(0, 16); // BI_RGB
header.writeUInt32LE(xor.length + mask.length, 20);

const image = Buffer.concat([header, xor, mask]);

const dir = Buffer.alloc(6);
dir.writeUInt16LE(0, 0);
dir.writeUInt16LE(1, 2); // type: icon
dir.writeUInt16LE(1, 4); // one image

const entry = Buffer.alloc(16);
entry[0] = 0; // 0 means 256
entry[1] = 0;
entry[2] = 0; // no palette
entry[3] = 0;
entry.writeUInt16LE(1, 4); // planes
entry.writeUInt16LE(32, 6); // bit count
entry.writeUInt32LE(image.length, 8);
entry.writeUInt32LE(22, 12); // offset past dir + entry

fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(OUT, Buffer.concat([dir, entry, image]));

console.log(`  wrote    ${path.relative(process.cwd(), OUT)}  (${SIZE}×${SIZE}, ${image.length} bytes)`);
