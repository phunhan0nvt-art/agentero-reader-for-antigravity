# Agentero Reader for Antigravity

Windows 预览版。独立的社区插件，非 Google 或 Agentero 官方产品。

在反重力侧栏阅读你自己的 Agentero 文献。选中正文后点「问反重力」，先写问题，点「发送」后才附上选文与页码。也支持 PDF 目录（无书签时尝试从正文提取）、中英对照、选文高亮和批注，以及可跳转到 PDF 页码的只读 Markdown 笔记。

## 安装

1. 安装 Windows 版 Antigravity（包含 agy 命令）、Agentero、uv 和 Node.js 22 或更新版本。将 uv 和 node 加入 PATH；已经打开的 Antigravity 可能需要重开来读取新的 PATH。先在 Agentero 中创建或打开自己的库并导入一份 PDF。
2. 下载或克隆本仓库。在仓库目录打开 PowerShell，执行：

       agy plugin validate --strict .
       agy plugin install .

3. 在 Antigravity 的 Plugins → Installed 启用 Agentero Reader for Antigravity。按提示填写 Agentero 文献库根目录的绝对路径，不是 PDF 文件路径。
4. 打开聊天右侧的插件面板，选择 Agentero Reader for Antigravity。正文拖选一段，点「问反重力」，看到输入框即说明新版界面已加载。

初次运行时，uv 可能需要联网安装 Python 和 PyMuPDF。预览版寻找 Agentero Windows 桌面安装附带的命令行程序；仅安装到自定义路径的用户可以在启动 Antigravity 前设置 AGENTERO_CLI 为对应的可执行文件绝对路径。翻译需要 agy 已登录，且 Antigravity 有可见且可识别的模型选择器。尚未验证 macOS、Linux 或所有 Antigravity 版本。

## 数据流

- 不附带论文、译文、笔记或库数据。阅读时在本机访问所选文献库；启用批注时会写入该库。译文缓存在本机插件数据目录。
- 点「发送」会把选文、页码和你的问题交给当前 Antigravity 聊天。使用翻译时，本机 agy 会把要翻译的文字和必要的上下文送给所选模型。只阅读、打开提问框或取消，不会因提问功能发消息。

## 从源代码构建

源文件在 source/。在 source/ 中运行 npm install、npm run build、npm run build:extractor，可重建前端和 PDFium 提取器；默认安装直接使用随仓库附带的构建产物。第三方归属见 THIRD_PARTY_NOTICES.md。
## 许可证

本插件自身代码按 GNU Affero General Public License v3.0 only（AGPL-3.0-only）发布，见 LICENSE。第三方代码和字体保留各自许可证，见 THIRD_PARTY_NOTICES.md 与 licenses/。
