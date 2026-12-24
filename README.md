# Java2Bedrock Universal Converter & Scaffolding

Bộ công cụ ngoại tuyến toàn diện chuyển đổi **Minecraft Java Resource Pack (1.14 ➔ 26.3+)** sang **Minecraft Bedrock Edition (`.mcpack`)**, **GeyserMC Custom Mappings (`format_version: 2` & `v1`)**, và **Geyser Companion Extension (2.11+)** — tích hợp sẵn hệ thống **Project Scaffolding kiểu Nexo**.

---

## ✨ Ma trận Tính năng (Feature Matrix)

| Hạng mục | Hỗ trợ | Chi tiết kỹ thuật |
| :--- | :---: | :--- |
| **Items 2D & 3D** | ✅ | Hỗ trợ cả `CustomModelData` cổ điển (1.14 – 1.21.1) và `item_model` / Data Components (1.21.2 – 26.3+). Giải quyết đệ quy sâu chuỗi kế thừa `parent`. |
| **Display Transforms (Kas-tle 4-bone)** | ✅ | Phân tách ma trận xoay/dịch/tỉ lệ trên 4 xương (`root_item` ➔ `_x` ➔ `_y` ➔ `_z`), đồng bộ tay phải/trái (`main_hand`, `off_hand`/`offhand`), góc nhìn thứ nhất/thứ ba và slot đầu (`head`). |
| **Bow, Crossbow & Spear** | ✅ | Tự động tạo Render Controller riêng (`controller.render.j2b_bow`, `j2b_crossbow`) hiển thị đầy đủ các frame kéo cung có mũi tên, nỏ nạp tên/pháo hoa; hỗ trợ vũ khí `*_spear` (1.21.11+) như item cầm tay 3D/2D. Custom `minecraft:trident` được bỏ qua để giữ nguyên đinh ba và projectile vanilla trên Bedrock. |
| **Icon 3D Isometric 128px** | ✅ | Rasterize model 3D theo `display.gui` đã resolve, giữ gốc `[8,8,8]` và khung chiếu 16 đơn vị; chỉ thu nhỏ phép chiếu khi icon tràn khung (dùng `--preserve-gui-framing` để giữ phần tràn). Hỗ trợ element rotation, UV và supersampling. Ánh sáng và độ che khuất vẫn là xấp xỉ, chưa thay thế ảnh từ client Java. |
| **Tranh treo tường & Nội thất (`ItemDisplay`)** | ✅ | Tự động bù trừ tọa độ giúp tranh treo tường (`wall_painting`) nằm sát mặt block (`y=0.0, z=tz+5`), thu nhỏ tỉ lệ cầm tay góc nhìn thứ nhất (`0.25x`) và xuất `furniture_registry.json`. |
| **Custom Armor, Tintindex & Flipbook** | ✅ | Chuyển đổi giáp tùy chỉnh (`equippable`) sang attachables giáp humanoid, hỗ trợ nhuộm màu (`tintindex`) và hoạt ảnh `.png.mcmeta` (`flipbook_textures.json`). |
| **Custom Blocks** | ✅ | Chuyển đổi trạng thái `NoteBlock`, `Tripwire`, `Mushroom` sang `blocks.json`, `terrain_texture.json` và `custom_mappings/blocks.json`. |
| **Custom Mobs (`.bbmodel`)** | ✅ | Đọc trực tiếp file Blockbench (`.bbmodel`), xuất thực thể Bedrock, geometry, keyframe animation, animation controller và `mob_registry.json`. |
| **Scaffolding kiểu Nexo (`scaffold` / `build`)** | ✅ | Khởi tạo khung dự án chuẩn từ YAML (`items/`, `blocks/`, `furniture/`, `mobs/`) và biên dịch đồng thời ra **Java Pack `.zip` + Bedrock `.mcpack` + Geyser Mappings** từ một nguồn duy nhất. |

---

## ⚖️ So sánh với Nexo Scaffolding

| Tiêu chí | Nexo Scaffolding | Java2Bedrock (`j2b`) |
| :--- | :--- | :--- |
| **Môi trường chạy** | Phụ thuộc plugin thương mại đóng mã nguồn | **100% Độc lập, Offline & Mã nguồn mở** (CLI + GitHub Actions) |
| **Đầu vào hỗ trợ** | Chỉ định dạng dự án Nexo | Mọi Java Pack (`ItemsAdder`, `Nexo`, `Oraxen`, Vanilla 1.14–26.3+) **VÀ** YAML Scaffold |
| **Bow / Crossbow 3D** | Thường mất mũi tên khi kéo cung trên Geyser | `j2b_bow`/`j2b_crossbow` chọn frame kéo/nạp theo trạng thái sử dụng |
| **Geyser Mappings v2** | Xuất một kiểu cố định | Phân loại thông minh `"type": "legacy"` (cho CMD) và `"type": "definition"` (cho `item_model`) |
| **Báo cáo kiểm toán** | Không có | Xuất `conversion_report.json` chi tiết tới từng tài nguyên (`converted`, `approximated`, `skipped`) |

---

## 🚀 Hướng dẫn Sử dụng CLI

### 1. Chuyển đổi trực tiếp Java Resource Pack có sẵn (`convert`)
```bash
python3 cli.py convert \
  --input /path/to/java_pack.zip \
  --output ./output \
  --name MyServerPack \
  --namespace j2b \
  --icon-size 128 \
  --report ./output/conversion_report.json
```
*(Lưu ý: Cú pháp truyền thống `python3 cli.py --input ...` không cần từ khóa `convert` vẫn được hỗ trợ 100%).*

Với **Oraxen**, đầu vào là Java pack đã sinh (thường ở
`plugins/Oraxen/pack/pack.zip`), không phải thư mục YAML `items/`. Bộ chuyển đổi
đọc model, texture, `item_model` và CMD trong pack; không chuyển các mechanic của
Oraxen thành hành vi Bedrock. Glyph bitmap đơn dùng ký tự ngoài vùng private-use
(ví dụ `U+A410` của Oraxen) cũng được xuất. Font có tên riêng, animation chữ và
GUI lớn vẫn cần kiểm tra trên client; không coi việc sinh pack thành công là
nghiệm thu toàn bộ tính năng.

### 2. Khởi tạo & Build dự án mới theo phong cách Nexo (`scaffold` & `build`)
```bash
# Bước 1: Tạo khung dự án mẫu (items, blocks, furniture, mobs, textures, models)
python3 cli.py scaffold MyCustomPack --output ./projects

# Bước 2: Chỉnh sửa YAML hoặc thêm ảnh/model vào ./projects/MyCustomPack/

# Bước 3: Biên dịch đồng thời ra Java Pack (.zip) + Bedrock (.mcpack) + Geyser Mappings
python3 cli.py build --project ./projects/MyCustomPack --output ./projects/MyCustomPack/build
```

---

## 🛠️ Hướng dẫn Cài đặt lên Server GeyserMC

1. **Cài đặt Bedrock Resource Pack (`.mcpack`)**:
   Copy file `<PackName>.mcpack` vào thư mục:
   ```text
   plugins/Geyser-Spigot/packs/
   ```
2. **Cài đặt Geyser Custom Mappings (`items_v2.json` & `blocks.json`)**:
   Copy các file trong `custom_mappings/` (`items_v2.json`, `blocks.json`, `furniture_registry.json`, `mob_registry.json`) vào:
   ```text
   plugins/Geyser-Spigot/custom_mappings/
   ```
3. **Cài đặt Geyser Companion Extension (Tùy chọn cho Furniture / ModelEngine Mobs)**:
   Copy `extension/J2BCompanionExtension.jar` vào:
   ```text
   plugins/Geyser-Spigot/extensions/
   ```
4. Khởi động lại server (hoặc chạy `/geyser reload`) và kết nối lại từ client Bedrock.

---

## Chuyển furniture Oraxen sang ItemDisplay

Bản 1.1.0 có lệnh riêng cho furniture Oraxen dùng Armor Stand. Sau khi cài bằng
`python -m pip install .`, dùng `java2bedrock` hoặc chạy từ source như sau.

```bash
python cli.py migrate-furniture \
  --furniture furniture.yml \
  --java-pack pack.zip \
  --bedrock-pack original.mcpack \
  --mappings custom_mappings/items_v2.json \
  --output migrated
```

Đầu vào cần có `mechanics.furniture.appearance.model`, mapping riêng
`oraxen:furniture/<id>` và attachable J2B dùng bốn bone trong pack Bedrock.
Lệnh tính đáy từ tám đỉnh của từng khối sau biến đổi. Hỗ trợ góc xoay ngang của
head và một chỗ ngồi XYZ. Model treo, ghế nhiều tầng và hitbox đặc biệt cần kiểm
tra thủ công.

### Plugin J2BDisplayBridge cho Bedrock

[Tải J2BDisplayBridge 1.0.0.jar](https://github.com/minsdevv/java2bedrock/releases/download/display-bridge-v1.0.0/J2BDisplayBridge-1.0.0.jar) · [Hướng dẫn và xử lý lỗi](display-bridge/README.md)

1. Trên Paper/Purpur **26.3**, cài PacketEvents **2.15.1** và Floodgate hoặc Geyser-Spigot. Nếu Geyser ở proxy, cấu hình Floodgate trên backend.
2. Chép JAR vào `plugins/` của backend, tắt cầu nối ItemDisplay khác nếu có, rồi khởi động lại. Không cần MinsCore. Companion là extension riêng của Geyser.
3. Dùng `/j2bdisplay <tên người chơi>` để kiểm tra `Bedrock=true` và số lượt chuyển đổi. Quyền `j2bdisplay.status` mặc định dành cho OP.

Plugin xử lý mọi ItemDisplay cho người chơi Bedrock. Vị trí ngồi và hitbox vẫn do plugin nội thất quản lý.

### Tệp sau khi chuyển đổi

Chọn thư mục đầu ra chưa tồn tại. Sao lưu trước khi thử trên server riêng.

| File | Cách dùng |
|---|---|
| `furniture.yml` | Đối chiếu rồi thay file items tương ứng trong Oraxen. YAML xuất lại sẽ mất comment. |
| `display-models.zip` | Thêm vào `plugins/Oraxen/pack/uploads/` và tạo lại pack Java. |
| `display.mcpack` | Thay bản pack Bedrock cũ trong Geyser, giữ mapping hiện tại. |
| `report.json` | Kiểm tra offset và vị trí ghế đã tính theo từng ID. |

Dùng `--overrides overrides.json` để hiệu chỉnh từng mẫu. Ví dụ
`{"desk_chair":{"seat_index":1,"mount_height":1.48125}}` chọn khối có diện tích
chiếu ngang lớn thứ hai. Chỉ số bắt đầu từ 0. `mount_height` là độ cao điểm
gắn hành khách theo block, mặc định 1.48125. Có thể đặt `z` và `barriers`
riêng. Kiểm tra đồ đặt mới trên cả Java và Bedrock. Lệnh không chỉnh entity
đã lưu trong world. Chức năng này chạy qua CLI, workflow Issues chỉ nhận pack Java.

## Kiểm chứng hiển thị Java / Bedrock

Model, pose slot và animation cánh tay là ba lớp riêng. Converter dùng display Java
cho từng tay/góc nhìn, giữ local item-node transform quanh gốc model và bù head scale
của small armor stand. Vùng visibility theo kích thước/pose model; không thu nhỏ geometry dài. Phụ kiện generated 2D phía trước mặt có clearance cho lớp skin ngoài Bedrock. Custom `minecraft:trident` được bỏ qua để tránh giới hạn renderer hardcoded của `minecraft:thrown_trident` và xung đột animation trên Bedrock; vũ khí dạng giáo nên dùng base `*_spear` (1.21.11+) hoặc vũ khí cận chiến chuẩn. Cung và khiên custom cần mở rộng điều kiện controller người
chơi vì controller vanilla kiểm tra tên item vanilla.

Pack có cung/khiên sẽ xuất `animation_controllers/j2b_player.animation_controllers.json`,
ghi đè `controller.animation.player.root` từ bản tham chiếu Mojang được ghi trong
`src/converter/references/README.md`. Nếu pack khác cũng thay controller này thì cần
merge; phải kiểm tra tương thích với phiên bản Bedrock đích.

`tests/tools/JavaRenderOracle.java` chạy phép transform của client Java 26.2 thật
với client JAR và JOML do người dùng cung cấp. Oracle xác minh phép toán model;
chưa chứng nhận toàn bộ pose tay, camera, ánh sáng hay chuyển động trong Bedrock.
Muốn đối chiếu pixel chính xác cần chụp bằng client Java cùng phiên bản pack.

---

## 🤖 Tự động hóa qua GitHub Issues
1. Vào tab **Issues** trên kho lưu trữ GitHub của dự án.
2. Chọn mẫu **"📦 Convert Java Resource Pack to Bedrock (.mcpack)"**.
3. Dán link tải trực tiếp (Direct Download URL) của file `.zip` Java Resource Pack và nhấn **Submit new issue**.
4. GitHub Actions sẽ tự động chạy chuyển đổi, đính kèm gói `.mcpack` + `custom_mappings` và đóng Issue khi hoàn tất.
