# netease-to-international

将网易版 Minecraft 存档转换为国际版 Bedrock 格式，生成可导入 iOS/Android 国际版的 `.mcworld` 文件。

## 解决的问题

网易版与国际版的核心差异：

| 问题 | 说明 |
|---|---|
| LevelDB 加密 | 网易对所有 db 文件（.ldb / MANIFEST / CURRENT）使用 XOR 加密，密钥 `88329851`，并添加 4 字节魔术头 `0x801D3001` |
| level.dat 字段 | 包含网易专属字段 `neteaseEncryptFlag`、`neteaseStrongholdSelectedChunks` |
| 版本兼容性 | `MinimumCompatibleClientVersion` 需调整为国际版可接受的范围 |

## 环境要求

- Python 3.10+
- [uv](https://github.com/astral-sh/uv)

## 安装

```bash
git clone <repo>
cd netease-to-international
uv sync
```

## 使用

```bash
# 基本用法（自动备份 level.dat，输出同名 .mcworld）
uv run netease_to_international.py /path/to/存档文件夹

# 指定输出路径
uv run netease_to_international.py /path/to/存档文件夹 -o ~/Desktop/output.mcworld

# 不备份 level.dat
uv run netease_to_international.py /path/to/存档文件夹 -n
```

存档文件夹结构应为：

```
存档文件夹/
├── level.dat
├── levelname.txt
└── db/
    ├── *.ldb
    ├── MANIFEST-*
    └── CURRENT
```

## 导入 iOS

1. 运行脚本生成 `.mcworld` 文件
2. 通过 AirDrop 或 iCloud Drive 传至 iPhone
3. 点击文件 → 选择「用 Minecraft 打开」

## 工作原理

1. **解密 LevelDB**：检测 `0x801D3001` 魔术头，去除后 XOR 解密（密钥 `88329851`）
2. **修改 level.dat**：删除网易字段，添加 `baseGameVersion`，调低 `MinimumCompatibleClientVersion`
3. **保留原始版本号**：`lastOpenedWithVersion` 不修改，让国际版客户端自动执行方块格式升级
4. **打包**：将文件夹压缩为 `.mcworld`（标准 ZIP，文件在根目录）
