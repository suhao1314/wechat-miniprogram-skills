# 小程序运行图片的尺寸、格式和体积

新项目先给每个图片槽位定用途、宽高比和裁切方式。接手已有项目时，从目标页面的 WXML、WXSS、`app.json` 和现有设计找实际显示槽位，优先检查新增、替换和受影响的图片。先核对正常与选中图标是否共用同一画布、视觉中心和留白，再看哪些图片值得统一导出。将项目自带的运行图片、云端页面资源和用户上传内容分别核对，后两类需要单独抽样。

- 手机端正式位图默认只交付小写 `.jpg` 和 `.png`。照片和不透明大图优先试 JPG，有透明边缘的小图、图标和锐利线稿优先 PNG。扩展名必须与实际编码一致，改名无法转换编码。这是项目交付约定。平台组件支持的格式与具体入口限制以当前官方文档和真机测试为准。[微信官方 image 组件](https://developers.weixin.qq.com/miniprogram/dev/component/image.html)
- 记录实际显示尺寸、需要支持的机型及裁切方式。已明确固定比例或需要精确尺寸的槽位设定目标宽高。不同屏幕大小共用的图片根据实际最大显示槽位和真机清晰度定像素上限。由显示宽度和设备像素比估算候选，再对照真机表现。不要给所有图片统一导出 1x、2x 或 3x，也不要把设计标注的 rpx 直接当作源文件的像素数。只有渲染尺寸或宿主规范明确需要 1x，且验收能看清时，才采用 1x。
- 体积目标按用途设置。先把原图多余的画幅裁好，再缩到槽位需要的尺寸，透明图走 PNG 无损压缩，照片看实际画面逐档调整 JPG 质量。记录源图和候选的像素及字节数。手机上按实际显示大小复核人脸与文字、边缘、透明底、暗部色阶、普通态和选中态。选择通过复核的较小版本。
- 核对本地图片放在哪个包。原生 `tabBar` 图标与首开必要小图按宿主入口要求放置。单个分包使用的资源跟随该包，后续才展示的大图优先评估 CDN 或云存储，并测弱网加载和占位。改名或换路径后查找旧引用，编译并打开受影响的页面。预检输出是 L1 静态证据，微信开发者工具包体分析以及安卓和 iPhone 原尺寸显示各自留证。

## 用户上传与微信选图

明确要求只传压缩图时，搜全选图、原生头像、相机、恢复草稿和后台续传入口。图片专用 `wx.chooseMedia` 使用 `mediaType: ['image']` 和 `sizeType: ['compressed']`。同一入口也支持视频时，先选媒体类型，再调用对应的原生选择器。头像按钮拿到临时文件后仍要按头像尺寸压缩。上传前用 `wx.compressImage` 取得压缩文件，再校验该文件的像素、格式和字节数。压缩失败时保留编辑状态，提示重选。测试要证明传给上传接口的是压缩产物，尤其覆盖小 JPEG、带透明背景的 PNG 和恢复任务。相册与相机上的“原图”选项需用安卓与 iPhone 真机核实。 [微信选取媒体](https://developers.weixin.qq.com/miniprogram/dev/api/media/video/wx.chooseMedia.html) · [微信压缩图片](https://developers.weixin.qq.com/miniprogram/dev/api/media/image/wx.compressImage.html)

## 可复跑的只读预检

脚本依赖 Pillow。环境已有 Pillow 就直接使用，缺少时按项目依赖管理方式安装。传明确的运行图片目录或文件，设计源文件、压缩候选和旧版素材分别检查。目录递归只找常见图片后缀，跳过版本控制与依赖目录。单个文件参数可检查未知后缀或误命名文件。可重复传入同类文件，退出码 0 表示所查图片通过当前条件，1 表示发现问题，2 表示参数、来源或执行错误。

```powershell
python -B scripts/audit_miniprogram_images.py path/to/runtime-assets
python -B scripts/audit_miniprogram_images.py path/to/icon.png --size 64x64 --max-kib 12
python -B scripts/audit_miniprogram_images.py path/to/cover.jpg --max-size 960x540 --max-kib 120
```

第三条示例中的像素上限和文件体积是项目预算示例。审查混合目录时先看输出的真实格式、尺寸和体积，再按各图用途加条件。脚本看不到动态 URL、引用关系或视觉质量，读到的尺寸会应用文件方向信息。遇到动画或 CMYK 图片时先确认视觉用途，再决定转换方式。

## 导出优化候选

单文件导出在指定的新路径写入候选，保留源图，并拒绝覆盖及会丢透明数据或动画帧的导出。有像素上限时等比缩小，无需放大的图片保持原尺寸。需要精确裁切时先在编辑器定画面，再用 `--size` 校验。JPG 默认质量 85，可按照片逐档调整。若压缩候选超过传入的体积目标，脚本报出字节数并保留目标路径可用。

```powershell
python -B scripts/audit_miniprogram_images.py path/to/source.png --output path/to/candidate.png --max-size 160x160 --max-kib 30
python -B scripts/audit_miniprogram_images.py path/to/source.jpg --output path/to/candidate.jpg --max-size 960x540 --quality 82 --max-kib 120
```

交付时留下对照证据。列出图片槽位、源文件与候选的编码、像素尺寸和字节数，记录模拟器或真机的页面与状态。有清晰度、透明、变色或裁切问题就保留更清楚的候选并说明取舍。

不同压缩档位的候选有时会比源图更大。源图已满足格式、尺寸、体积和显示要求时，可以保留体积更小的源图。
