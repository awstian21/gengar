"""
Generate icon.ico for GENGAR OS.
Requires Pillow: pip install pillow
If Pillow is not available, creates a minimal valid PNG placeholder.
"""
import struct
import zlib
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

def make_png_minimal(width, height, color_rgb):
    """Create a minimal valid PNG with a solid colour."""
    def make_chunk(chunk_type, data):
        chunk_len = struct.pack('>I', len(data))
        chunk_data = chunk_type + data
        crc = struct.pack('>I', zlib.crc32(chunk_data) & 0xFFFFFFFF)
        return chunk_len + chunk_data + crc

    # Signature
    sig = b'\x89PNG\r\n\x1a\n'

    # IHDR
    ihdr_data = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    ihdr = make_chunk(b'IHDR', ihdr_data)

    # IDAT — raw image data (filter byte 0 per scanline)
    r, g, b = color_rgb
    raw = b''.join(b'\x00' + bytes([r, g, b] * width) for _ in range(height))
    compressed = zlib.compress(raw, 9)
    idat = make_chunk(b'IDAT', compressed)

    # IEND
    iend = make_chunk(b'IEND', b'')

    return sig + ihdr + idat + iend


def generate_with_pillow():
    from PIL import Image, ImageDraw, ImageFont
    sizes = [256, 128, 64, 48, 32, 16]
    images = []
    for size in sizes:
        img = Image.new('RGBA', (size, size), (0, 0, 0, 255))
        draw = ImageDraw.Draw(img)

        # Green glowing background circle
        margin = size // 8
        draw.ellipse(
            [margin, margin, size - margin, size - margin],
            fill=(0, 30, 0, 255),
            outline=(0, 255, 65, 255),
            width=max(1, size // 20),
        )

        # Letter G centred
        font_size = size // 2
        try:
            # Try a system monospace font
            font = ImageFont.truetype('cour.ttf', font_size)
        except Exception:
            try:
                font = ImageFont.truetype('DejaVuSansMono.ttf', font_size)
            except Exception:
                font = ImageFont.load_default()

        text = 'G'
        try:
            bbox = draw.textbbox((0, 0), text, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
        except AttributeError:
            tw, th = draw.textsize(text, font=font)

        x = (size - tw) // 2
        y = (size - th) // 2 - size // 16
        draw.text((x, y), text, fill=(0, 255, 65, 255), font=font)

        images.append(img)

    ico_path = os.path.join(SCRIPT_DIR, 'icon.ico')
    # Save with all sizes
    images[0].save(ico_path, format='ICO', sizes=[(s, s) for s in sizes],
                   append_images=images[1:])
    print(f'Icon saved: {ico_path}')


def generate_fallback_png():
    """Create a 256x256 solid green PNG as a last resort."""
    png_data = make_png_minimal(256, 256, (0, 200, 50))
    png_path = os.path.join(SCRIPT_DIR, 'icon.png')
    with open(png_path, 'wb') as f:
        f.write(png_data)
    print(f'Fallback PNG saved: {png_path}')


if __name__ == '__main__':
    try:
        generate_with_pillow()
    except ImportError:
        print('Pillow not found — generating minimal fallback PNG')
        generate_fallback_png()
    except Exception as e:
        print(f'Pillow failed ({e}) — generating minimal fallback PNG')
        generate_fallback_png()
