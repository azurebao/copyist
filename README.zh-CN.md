# Copyist

在自己的电脑上，把文档照片和扫描件变成经过核对、可以搜索的文字。

[English](README.md)

Copyist 用 [Tesseract](https://github.com/tesseract-ocr/tesseract) 识别一个文件夹里的图片和 PDF，也可以按你的选择再请 AI 模型读一遍。之后你对照原图，逐页核对文字稿。它原本是为档案和历史研究做的，但任何一堆拍下来的纸页都能用。

- **你的文件夹，你的文件。** 指定一个放照片（JPEG、PNG、TIFF、iPhone 的 HEIC 等）或 PDF 的文件夹，每一页生成一个 Markdown 文件，相关信息写在文件开头。不用数据库，不用注册账号，原文件不会被改动。
- **自带 Tesseract。** 自动把页面转正、拉直。只有确实读得更好时，才保留这一步调整。
- **用哪个模型都行，也可以不用。** 支持 Claude、OpenAI、Gemini、OpenRouter、DeepSeek、通义千问，以及任何 OpenAI 兼容的服务，也支持用 Ollama、LM Studio 在自己电脑上跑模型。流程是先用 Tesseract 识别，再让模型对照图片和初稿重新读一遍。不用模型时，资料不会离开你的电脑。
- **左右对照核对。** 左边看图（可放大、拖动），右边改文字，可以比较 Tesseract 和模型的结果，逐页标为「已核对」。你改过的文字绝不会被覆盖：之后机器重新识别的结果会放在旁边，供你比较、选用。
- **档号识别。** 自动找出页面上的档号，比如 `MS/12/3`、`FO 371/12345`，也可以添加自己的档号写法。确认一页的档号后，可以一键沿用到后面的页。还可以导入 CSV 格式的档案目录，查看题名、日期，以及推荐的对应条目。
- **页码识别。** 自动读出页边印的页码作为建议，依据清楚的可以一次全部确认；还会指出跳号和重复，比如漏拍或重拍了一页。
- **资料库和导出。** 搜索所有文字稿，按状态或档号筛选，导出为 Markdown、纯文本、CSV 或 JSON。

## 安装

**macOS 和 Linux：** 打开「终端」，运行：

```sh
curl -fsSL https://raw.githubusercontent.com/azurebao/copyist/main/install.sh | sh
```

安装程序会装好 Tesseract 和语言包：macOS 上通过 [Homebrew](https://brew.sh)，需要先装好它；Linux 上通过 apt、dnf 或 pacman。Copyist 本身装在 `~/.copyist` 里自己的 Python 环境中，并会添加一个 `copyist` 命令。要更新，再运行一次即可。

**Windows：** 打开 PowerShell，运行：

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/azurebao/copyist/main/install.ps1 | iex"
```

需要的话，它会用 `winget` 装好 Tesseract 和 Python，并在开始菜单和桌面放上 Copyist 图标。

## 使用

在终端输入：

```sh
copyist
```

它会在浏览器里打开 `http://127.0.0.1:8765`。使用期间请保持终端窗口开着；要退出，在终端按 Ctrl+C。界面有五个标签页：

1. **识别：** 选文件夹，选识别方式（只用 Tesseract、只用模型，或两者都用），勾选页面上的语言，然后开始。结果默认放在文件夹里的 `copyist-output`。
2. **核对：** 原图和文字稿左右并排。改好文字、定好档号，然后点「核对完，下一页」（⌘/Ctrl+回车）。Alt+← / Alt+→ 翻页。
3. **补录：** 识别失败或没有识别出文字的页会列在这里。可以旋转后重试、改用模型、自己录入，或者标为空白页。
4. **资料库：** 搜索和阅读所有文字稿、导入档案目录、导出。
5. **设置：** 选择模型、默认语言、档号格式，以及发给模型的说明。

不开浏览器也可以：

```sh
copyist ocr "/照片/所在/文件夹" --mode tesseract --lang chi_sim+eng
copyist doctor        # 检查 Tesseract、PDF 和 HEIC 支持是否装好
```

## 接模型

在「设置 → 模型」里选服务、粘贴 API 密钥，再写一个能接收图片的模型名称。「列出模型」可以看这个服务提供哪些模型；「测试」会发一张小图片，确认模型能读图。

Claude 走的是 Anthropic 官方 SDK，默认模型是 `claude-opus-5-5`。密钥留空时，会使用 `ANTHROPIC_API_KEY` 环境变量，或 `ant auth login` 的登录。其他服务都按 OpenAI 兼容方式连接，服务地址会自动填好。Ollama、LM Studio 不需要密钥。

密钥只保存在你电脑上的 Copyist 设置文件里，只有你能读取，也不会再发回浏览器页面。

**隐私：** 只用 Tesseract，或者用本机模型时，资料不会离开你的电脑。用云端模型识别时，这一页的图片（以及 Tesseract 初稿）会用你的账号发送给你选择的服务，并适用它的条款。除了你要求下载识别语言时，Copyist 本身不会连接别处，只在 `127.0.0.1` 上运行。

## 结果在哪里

```
你的文件夹/
  IMG_0001.jpg                 原文件，不会被改动
  copyist-output/
    IMG_0001.md                每页一个文字稿
    report.p003.md             report.pdf 的第 3 页
    exports/                   「资料库 → 导出」生成的文件
    .copyist/                  各识别引擎的原始结果、档号、档案目录
```

**识别语言：** 安装程序会装好 Tesseract 的语言包（macOS 上经你同意装全部语言；Linux 上装常用的一组；Windows 上只有英文）。之后要加语言，在「设置 → 添加识别语言」里下载即可：它只会从 GitHub 上的 Tesseract 项目下载这一种语言，不会发送任何其他东西。

每个 Markdown 文件开头记录了来源、状态、档号、识别方式等信息，Obsidian 等工具都能读。用任何编辑器修改这些文件都可以；Copyist 发现文件在别处改过时，不会覆盖你的文字。

## 档号和档案目录

Copyist 会把在文字里找到的档号列出来，但要你确认后才算数。它默认能认出常见的斜杠写法：`MS/12/3`、`HO 45/9876`、`FO 371/12345`。

其他写法可以在「设置 → 档号识别」里添加，每行一个正则表达式：

```
Add MS \d+(?:/\d+)*
J\d{3}-\d{3}-\d{4}
第(\d+)卷
```

下面的「试一试」框可以边写边看效果。

档案目录：在「资料库 → 档案目录」里导入 CSV 表格。表格要有一列档号，列名可以是「档号」、reference、call number 或 shelfmark；题名、日期、描述这几列可有可无。`MS/12/1-MS/12/9`、`HO 45/1-40` 这样的范围也能认出。确认了档号的页会显示目录题名；没有档号的页，会根据页面上印的档号或共同的词，推荐可能对应的条目。

## 目前的不足和下一步计划

这是早期版本。整个流程（识别、核对、存入资料库、导出）已经能跑通，但有些材料还处理得不好：

- **中文识别还不够好用。** Tesseract 对中文、日文等非拉丁文字，以及竖排和手写，都识别得很差。这类材料请用模型来读：可以是云端服务，也可以是在自己电脑上用 LM Studio 或 Ollama 跑的模型。下一步计划接入[飞桨 PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)，改进内置的中文识别。
- **页码：** 目前能找到单独印在上下页边的页码，以及大写页眉行末尾的页码（比如「ANNUAL REPORT 9」）。印在其他位置的页码，需要自己填。
- **复杂版面：** 分栏、表格、几份文件拍在同一张照片里时，会按 Tesseract 的阅读顺序输出，请仔细核对，或改用模型。
- **本机模型比较慢：** 在自己电脑上跑的模型，每页可能要一分钟以上。

有问题或建议，欢迎在 GitHub 上提 issue。

## 更新和卸载

更新：再运行一次安装命令。

卸载：macOS 和 Linux 上，删除 `~/.copyist` 和 `copyist` 链接（在 `$(brew --prefix)/bin` 或 `~/.local/bin` 里）；Windows 上，删除 `%LOCALAPPDATA%\Copyist` 和快捷方式。你的文件夹和文字稿都不会被动到。

## 许可

MIT，见 [LICENSE](LICENSE)。
