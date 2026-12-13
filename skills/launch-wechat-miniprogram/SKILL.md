---
name: launch-wechat-miniprogram
description: 开发、排查、评审和发布微信小程序。按新建、接手、具体故障或发版选择相应流程。
---

# 微信小程序工作流

按当前请求和项目证据选择阶段。咨询或只读审查止于结论。已有项目局部问题从故障入口开始，单独的网站、App 用对应技能。完整方法见 [workflow.md](workflow.md)，按标题定位，重点看当前阶段的确认条件。

## 接手与排错

- 先核项目根、分支、环境和已有交接。已有 progress.md 或同类记录就沿用。项目使用本包模板时看 [state-persistence.md](references/state-persistence.md)，用 scripts/validate_project_state.py 校对，缺模板不阻塞排错。已上线项目的改动先读 [version-update.md](references/version-update.md) 并确认版本变更单。仅补受影响的确认。
- 从截图或报错文字还原入口与复现条件，按[开发阶段](references/development-stage.md)做最小源码盘点，分清页面、分包、组件、后端和当前真实行为。局部修复继承现有样式，复测原条件、同组件及相邻入口。状态生命周期、返回和慢请求看[性能](references/page-performance.md)，onShareAppMessage、通知等按[专项选择](references/project-workflow.md)查对应资料。
- 关键决定沿用有效确认。需要提问时用现有结构化提问工具，如 userask 或等价入口。不可用时立即回退为编号文字。涉及开发者工具、微信后台和腾讯云后台的实际操作，按完整方法的「桌面操作方式」明确“我操作”或“你操作”。高影响字段单独核对，登录、签名与凭证由本人处理。

## 新建与整体改版

先查完整方法「新项目入口硬门禁」。仅有“帮我做”“开始做”或产品名称，不构成跳过门禁的授权。每轮最多问三项关键问题。需求信息收齐后按顺序进行需求确认、首版范围确认、UI 方案确认、全部页面确认、正式图标和图片交付确认、书面开发方案确认。各项按实际答复推进，不能用前一项代替后一项。

- 设计查 [miniprogram-ui-adapter.md](references/miniprogram-ui-adapter.md) 和[设计阶段](references/design-stage.md)。不得把通用 Web UI Skill 作为默认设计来源。给三套微信端方案，选定后用高保真 HTML 原型逐页展示，做 WXML/WXSS 可落地检查。不要把 HTML 原型宣称为最终小程序效果。本地 PNG 等素材核路径、实际编码、压缩与真机尺寸。
- 环境准备查[环境阶段](references/environment-stage.md)。核 AppID、项目位置、基础库版本、域名与云环境，正式开发前最小试编译。按当前需要取用 miniprogram-development 和 cloudbase-code-review 等官方能力，不可用时按本包验证。
- 开发查[开发阶段](references/development-stage.md)和[经验](references/field-lessons.md)。所有云端写入校验身份、归属、角色、数据范围及幂等。旧 `wx.getUserInfo`、前端保存/上传 openid、固定 MD5 支付签名等历史例子须核现行规则后处理。

## 验收与发布

- 验收用[本地检查](references/local-release-checks.md)与适用的 scripts/validate_miniprogram_artifacts.py。区分 L1 静态、编译、模拟器、安卓、iPhone、体验版和正式环境。按需报告阻塞 / 建议 / 可选 / 通过。
- 发布前查[发布阶段](references/release-stage.md)与[审核](references/submission-and-moderation.md)。审核员可从首页直达或两次点击内进入申报功能。核实隐私接口与平台隐私保护指引一致，排除诱导分享。对“个人小程序不能做某类业务”这类说法，查当前官方类目、主体与真实后台。
- 真实支付、退款、下单、注销、删除、清空、解绑、外部通知等未明确授权一律安全跳过。上传、提审、发布、云函数部署和生产写入按各自授权处理。正式稿获确认不自动授权删除旧文件。

## 操作和示例

只要诊断就给可复现条件、证据和疑点，不改文件。例：点选照片后弹窗消失，分别试选择、取消、重选与上传返回，核原弹窗、图片与表单是否保留。先查页面生命周期和异步回调，不重走新项目访谈。若只见截图就写“尚未复现”。

桌面协作沿用当前任务已选方式。尚未决定时，先问“你操作我指导，还是我操作、你在扫码或实名时接手”。用户自选操作就只给步骤。没有设备或控制工具时给打码截图所需位置，不能报告真机通过。

配套文件按本技能目录的相对路径打开。如果看不到项目文件，只问缺少的目标平台、出错步骤和脱敏证据。先定位，再处理。
