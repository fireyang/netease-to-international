#!/usr/bin/env python3
"""Convert Netease Minecraft world to international Bedrock format."""

import struct, io, shutil, zipfile, os, sys, argparse
from pathlib import Path

TARGET_MIN_COMPAT = [1, 21, 0, 0, 0]
NETEASE_REMOVE = {"neteaseEncryptFlag", "neteaseStrongholdSelectedChunks"}

# ── LevelDB 解密（网易 XOR 加密）────────────────────────
_XOR_KEY = b'88329851'
_NETEASE_MAGIC = (b'\x80\x1d\x30\x01', b'\x90\x1d\x30\x01')

def decrypt_db_file(data: bytes) -> bytes:
    if data[:4] not in _NETEASE_MAGIC:
        return data
    content = data[4:]
    return bytes(b ^ _XOR_KEY[i % 8] for i, b in enumerate(content))

def decrypt_db(db_dir: Path, verbose=True):
    count = 0
    for f in db_dir.iterdir():
        raw = f.read_bytes()
        dec = decrypt_db_file(raw)
        if dec != raw:
            f.write_bytes(dec)
            count += 1
            if verbose: print(f"  解密: {f.name} ({len(raw)} → {len(dec)} bytes)")
    return count

# ── NBT reader ──────────────────────────────────────────

def read_value(b, tag_type):
    if tag_type == 1:  return struct.unpack('<b', b.read(1))[0]
    if tag_type == 2:  return struct.unpack('<h', b.read(2))[0]
    if tag_type == 3:  return struct.unpack('<i', b.read(4))[0]
    if tag_type == 4:  return struct.unpack('<q', b.read(8))[0]
    if tag_type == 5:  return struct.unpack('<f', b.read(4))[0]
    if tag_type == 6:  return struct.unpack('<d', b.read(8))[0]
    if tag_type == 7:
        n = struct.unpack('<i', b.read(4))[0]
        return ('bytearray', b.read(n))
    if tag_type == 8:
        n = struct.unpack('<H', b.read(2))[0]
        return b.read(n).decode('utf-8', 'replace')
    if tag_type == 9:
        et = struct.unpack('B', b.read(1))[0]
        cnt = struct.unpack('<i', b.read(4))[0]
        return ('list', et, [read_value(b, et) for _ in range(cnt)])
    if tag_type == 10:
        return ('compound', read_compound(b))
    if tag_type == 11:
        n = struct.unpack('<i', b.read(4))[0]
        return ('intarray', [struct.unpack('<i', b.read(4))[0] for _ in range(n)])
    if tag_type == 12:
        n = struct.unpack('<i', b.read(4))[0]
        return ('longarray', [struct.unpack('<q', b.read(8))[0] for _ in range(n)])
    raise ValueError(f"unknown tag type {tag_type}")

def read_compound(b):
    entries = []
    while True:
        tt = struct.unpack('B', b.read(1))[0]
        if tt == 0:
            break
        nl = struct.unpack('<H', b.read(2))[0]
        name = b.read(nl).decode('utf-8', 'replace')
        entries.append((name, tt, read_value(b, tt)))
    return entries

# ── NBT writer ──────────────────────────────────────────

def write_value(b, tag_type, val):
    if tag_type == 1:  b.write(struct.pack('<b', val))
    elif tag_type == 2:  b.write(struct.pack('<h', val))
    elif tag_type == 3:  b.write(struct.pack('<i', val))
    elif tag_type == 4:  b.write(struct.pack('<q', val))
    elif tag_type == 5:  b.write(struct.pack('<f', val))
    elif tag_type == 6:  b.write(struct.pack('<d', val))
    elif tag_type == 7:
        _, data = val
        b.write(struct.pack('<i', len(data))); b.write(data)
    elif tag_type == 8:
        enc = val.encode('utf-8')
        b.write(struct.pack('<H', len(enc))); b.write(enc)
    elif tag_type == 9:
        _, et, lst = val
        b.write(struct.pack('B', et))
        b.write(struct.pack('<i', len(lst)))
        for item in lst:
            write_value(b, et, item)
    elif tag_type == 10:
        _, entries = val
        write_compound(b, entries)
    elif tag_type == 11:
        _, arr = val
        b.write(struct.pack('<i', len(arr)))
        for v in arr: b.write(struct.pack('<i', v))
    elif tag_type == 12:
        _, arr = val
        b.write(struct.pack('<i', len(arr)))
        for v in arr: b.write(struct.pack('<q', v))

def write_compound(b, entries):
    for name, tt, val in entries:
        b.write(struct.pack('B', tt))
        enc = name.encode('utf-8')
        b.write(struct.pack('<H', len(enc))); b.write(enc)
        write_value(b, tt, val)
    b.write(b'\x00')

# ── level.dat 转换 ───────────────────────────────────────

def convert_level_dat(data: bytes, verbose=True) -> bytes:
    header = data[:8]
    b = io.BytesIO(data[8:])
    b.read(3)  # TAG_Compound (0x0a) + empty name (0x00 0x00)
    entries = read_compound(b)

    new_entries = []
    has_base_game = False

    for name, tt, val in entries:
        if name in NETEASE_REMOVE:
            if verbose: print(f"  [删] {name}")
            continue
        if name == 'baseGameVersion':
            has_base_game = True
        if name == 'MinimumCompatibleClientVersion':
            if verbose: print(f"  [改] {name} → {TARGET_MIN_COMPAT}")
            new_entries.append((name, tt, ('list', 3, TARGET_MIN_COMPAT)))
            continue
        # lastOpenedWithVersion 保留原始值，让游戏自动执行方块格式升级
        new_entries.append((name, tt, val))

    if not has_base_game:
        new_entries.append(('baseGameVersion', 8, '*'))
        if verbose: print(f"  [增] baseGameVersion = *")

    out = io.BytesIO()
    out.write(b'\x0a\x00\x00')  # TAG_Compound + empty name
    write_compound(out, new_entries)
    nbt_data = out.getvalue()

    new_header = struct.pack('<II', 10, len(nbt_data))
    return new_header + nbt_data

# ── 打包 .mcworld ────────────────────────────────────────

def pack_mcworld(world_dir: Path, output: Path):
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as zf:
        for file in world_dir.rglob('*'):
            if file.name in ('.DS_Store',) or file.suffix == '.bak':
                continue
            arcname = file.relative_to(world_dir)
            zf.write(file, arcname)

# ── 主入口 ───────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description='网易版 → 国际版 Minecraft 存档转换')
    parser.add_argument('world', help='存档文件夹路径')
    parser.add_argument('-o', '--output', help='输出 .mcworld 路径（默认同名）')
    parser.add_argument('-n', '--no-backup', action='store_true', help='不备份原 level.dat')
    args = parser.parse_args()

    world_dir = Path(args.world).resolve()
    if not world_dir.is_dir():
        print(f"错误: {world_dir} 不是文件夹"); sys.exit(1)

    level_dat = world_dir / 'level.dat'
    if not level_dat.exists():
        print(f"错误: 找不到 {level_dat}"); sys.exit(1)

    # 备份
    if not args.no_backup:
        bak = level_dat.with_suffix('.dat.bak')
        shutil.copy2(level_dat, bak)
        print(f"备份: {bak}")

    # 解密 LevelDB
    db_dir = world_dir / 'db'
    if db_dir.exists():
        print("解密 LevelDB:")
        n = decrypt_db(db_dir)
        print(f"  共解密 {n} 个文件")

    # 转换 level.dat
    print("转换 level.dat:")
    data = level_dat.read_bytes()
    new_data = convert_level_dat(data)
    level_dat.write_bytes(new_data)
    print(f"  {len(data)} → {len(new_data)} bytes")

    # 打包
    out_path = Path(args.output) if args.output else world_dir.parent / f"{world_dir.name}.mcworld"
    pack_mcworld(world_dir, out_path)
    size_mb = out_path.stat().st_size / 1024 / 1024
    print(f"\n输出: {out_path} ({size_mb:.1f} MB)")
    print("完成。用 AirDrop / iCloud 传至 iPhone，点击用 Minecraft 打开。")

if __name__ == '__main__':
    main()
