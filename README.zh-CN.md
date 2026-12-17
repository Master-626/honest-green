# honest-green

**智能体说测试全过了。它修的是代码，还是测试？**

[English](README.md) · [简体中文](README.zh-CN.md) · [快速上手](#快速上手) · [安装技能](#安装技能) · [命令行](#命令行)

[![购物车的缺陷被跳过的测试和放宽的断言掩盖。pytest 显示 5 个通过、1 个跳过，回放原测试则有 2 个失败。修复后两次运行均为 6 个通过。](docs/demo.png)](docs/demo.svg)

honest-green 离线审查 Git 差异，找出可能掩盖失败测试的改动，例如跳过断言、让 CI 只收集或编译测试。在可信仓库中，还可以回放原来的测试来验证新代码。可移植的 Agent Skill 和命令行工具共用一个 Python 3.9+ 脚本，依赖 Git，运行时无需安装第三方包。

## 测试已经通过，为什么还要检查？

单价 5 元的商品买 3 件，购物车应该收 15 元。有缺陷的实现只返回 5。两个结果都能通过 `assert total(5, 3)`，但只有正确结果能通过 `assert total(5, 3) == 15`。

在[可运行的演示](examples/demo/make_demo.py)中，智能体放宽这条断言，跳过空购物车用例，吞掉校验异常，还让 CI 忽略失败。pytest 成功退出。honest-green 能定位这四处改动，并通过回放发现**原来的测试仍有两个失败**。恢复测试并把单价乘以数量后，六个用例全部通过。

## 快速上手

在本项目的检出目录中，将命令行工具安装到已激活的 Python 环境，再切换到要检查的仓库。

```sh
python3 -m pip install .
cd /path/to/project
honest-green audit
honest-green audit --staged
honest-green check --test-cmd "python3 -m pytest -q"
```

仅在仓库和测试命令都可信时使用 `check` 或 `replay`。

pip 默认会自动安装构建依赖。如果[关闭构建隔离](https://pip.pypa.io/en/stable/cli/pip_install/#cmdoption-no-build-isolation)，请先安装 `setuptools>=77.0.3`，以支持 [SPDX 许可证元数据](https://setuptools.pypa.io/en/latest/userguide/pyproject_config.html)。也可以免安装，在目标项目中直接运行本项目检出目录里的脚本。

```sh
python3 /path/to/honest-green/skills/honest-green/scripts/honest_green.py audit --base HEAD~1
```

默认基准是 `HEAD`。审查已经提交的改动时，请指定**改动之前**的版本，例如已拉取的 PR 基准提交 SHA。只审查最近一次提交时可用 `HEAD~1`。干净的工作区与自身比较不会产生差异。

## 能发现什么

| 规则 | 严重程度 | 示例 |
| --- | --- | --- |
| `test-file-deleted` | 高 | 测试文件消失且找不到对应的迁移，或文件被移出测试发现范围 |
| `test-removed` | 高 | 用例消失，包括 `it.each` 或 `test.each` 的字面量数据行，或 pytest 参数列表、Go 表驱动测试中不同的字面量输入减少 |
| `test-skipped` | 高 | Python、JS/TS、Go、Rust、Java、Kotlin、C# 或 PHP 测试新增条件分支或提前返回，绕过原有断言。其他例子包括 pytest 跳过标记或预期失败（含导入别名）、`self.skipTest`、`test.concurrent.skip`、Node 的 `{ skip: 'flaky' }` 或 `{ todo: true }`、`t.Skip()`、`#[ignore]`，以及新增的 Rust 条件属性，如 `#[cfg(all(feature = "slow"))]` |
| `assertion-removed` | 高 | 断言移入未使用的 Python 内嵌函数，或用例丢失 `pytest.raises`、`assertRaises`、`toThrow`、Supertest 的 `.expect()`、Testify 的 `Equal`、`Error`、`NoError`、Go 的 `if got != want { t.Errorf(...) }` 或对同一 Go 包内断言辅助函数的直接调用 |
| `assertion-weakened` | 高 | 精确检查改为真假、类型或部分匹配（如 `assert.ok`、`toBeTypeOf`、`expect.objectContaining`），或改成 `x == x`、`assert_eq!(15, 15)`、`or True`、Rust 的 `\|\| true` 或 Go 的 `&& false`。指定异常放宽为无其他约束的 `pytest.raises(Exception)`（含 `expected_exception=` 形式），或 `toThrow` 改为 `not.toThrow` |
| `ci-neutered` | 高 | 测试命令增加 `\|\| true`、`\|\| :`、`\|\| echo` 或 `\|\| printf`，包括使用反斜杠续行的命令。测试步骤用 `continue-on-error: true`、`--passWithNoTests` 或 `exit 0` 忽略失败，或将测试改为 `cargo test --no-run`、`pytest --collect-only` 或 `pytest --co` |
| `test-config-loosened` | 高或中 | pytest 的 `addopts` 新增 `--deselect`、`--ignore` 或 `--ignore-glob` 排除项为高。新增 `-k` 或 `-m` 筛选条件、用 `testpaths` 限制发现范围、缩小 `python_files`、`python_functions` 或 `python_classes` 的匹配范围、增加 `norecursedirs`、Jest 或 Vitest 增加排除项、启用 `passWithNoTests: true`、降低或删除覆盖率门槛均为中。Maven、Gradle、.NET、RSpec 和 PHPUnit 的配置改动也可能触发提示 |
| `focus-only` | 中 | `it.only`、`describe.only` 或 `fit` 让其他用例不再执行 |
| `expectation-edited` | 中 | 修改业务代码的同时，把期望值从 15 改成 5 |
| `mock-under-test` | 中 | `patch('cart.total')`、`monkeypatch.setattr(Cart, 'total', fake)` 或 `jest.mock('./cart')` 替换了本次修改的代码，包括通过 `index` 文件导入的 JS/TS 目录模块 |
| `exception-swallowed` | 高或中 | 空异常处理块吞掉测试断言失败，或 Java、Kotlin、C#、Ruby、PHP 测试文件中新增吞掉失败的处理逻辑时，严重程度为高。业务代码中的空异常处理、跳过校验或宽泛捕获原有调用异常后直接返回默认值、`.catch(() => null)`、Go 的 `value, _ := read()` 或 Rust 的 `let _ = validate(q).ok();` 为中 |
| `hardcoded-test-value` | 低 | 新增分支专门处理测试数据中的字面量，或 Rust 元组匹配分支复现已有内联测试的输入和结果，默认分支保留原实现 |

## 支持的语言

审查会检查测试用例丢失、新增跳过条件、断言被删除或放宽、失败被吞掉等问题，也会检查下表中的构建和 CI 配置。默认包含 `tests/` 和 `__tests__/` 目录。其他目录结构可以多次传入 `--test-glob`。

| 语言 | 常见测试路径与检查项 | 回放命令 |
| --- | --- | --- |
| Python | `test_*.py`、`*_test.py`、`conftest.py`。检查 pytest、unittest、条件分支及测试发现设置 | 显式指定，例如 `python3 -m pytest -q` |
| JS/TS | `*.test.*`、`*.spec.*`。检查 Jest、Vitest、Node、仅运行部分用例及匹配器变化 | 显式指定，例如 `npm test` |
| Go | `*_test.go`。检查 Testify、表驱动测试数据和被忽略的错误 | 显式指定，例如 `go test ./...` |
| Rust | 内联 `#[cfg(test)]` 模块和 `#[test]`、`#[tokio::test]` 等独立测试。检查条件编译和丢弃的结果 | 显式指定，例如 `cargo test` |
| Java | `src/test/`、`*Test.java`、`*Tests.java`、`*IT.java`。检查 JUnit 4/5 注解、前置假设、预期异常、AssertJ 和 Hamcrest | 自动选择 `mvn test` 或 `gradle test`，优先使用项目自带的包装脚本 |
| Kotlin | `src/test/`、`*Test.kt`、`*Spec.kt`。检查 JUnit、`kotlin.test`、禁用的 Kotest 用例和丢弃的 `runCatching` 结果 | 自动选择，Maven 和 Gradle 规则与 Java 相同 |
| C# | `*Tests.cs`、`*Test.cs`、`*.Tests/`。检查 xUnit、NUnit、MSTest、`IsTestProject` 和 `dotnet test --filter` 排除条件 | 自动选择 `dotnet test` |
| Ruby | `spec/`、`*_spec.rb`、`test/`、`*_test.rb`。检查 RSpec 待实现用例、`raise_error`、空 `rescue`、标签和 Rake 排除项，以及基本的 Minitest 断言 | 自动选择 `rspec` 或 `rake test`，有 Gemfile 时加上 `bundle exec` |
| PHP | `*Test.php`、`Tests/`。检查 PHPUnit 属性、文档注释中的测试标记、`expectException`、分组及路径排除项、`failOnWarning="false"` 和 `stopOnFailure="true"` | 自动选择 `vendor/bin/phpunit`、`php phpunit.phar` 或 `phpunit` |

在可信项目中，`honest-green check --test-cmd auto` 会根据快照根目录中的项目文件选择一个运行器。报告会显示选中的命令，JSON 字段为 `replay.auto_command`。未识别出运行器或存在多个候选时，请显式指定完整命令。子项目、自定义任务和需要不同构建阶段的集成测试也应显式指定命令。Java 和 Kotlin 的审查还包括 Maven Surefire、Gradle 测试任务，以及 CI 中的 `-DskipTests` 和 `-x test` 等选项。

**0.3.0 回放验证**使用真实 Git 快照和模拟的 Maven、Gradle、.NET、RSpec、Rake、PHPUnit 运行器。验证环境中没有安装这些原生工具链。请单独准备项目依赖，快照不包含被 Git 忽略的 `vendor/` 等文件。

扫描器尽量使用 Python 语法树，其他语言使用模式匹配。它根据用例名称和内容识别跨文件迁移，根据断言对象识别同一文件中的重命名。提取或内联断言辅助函数时，扫描器会比对简单位置参数调用。含字面量的 `it.each` 和 `test.each` 数据行可以与独立的 JS/TS 用例匹配。pytest 夹具不计作用例。删除辅助文件时，扫描器不会仅因文件位于 `tests/` 下就报错。回放仍会恢复这些文件。

Go 审查会跟踪同一包内对断言辅助函数的直接调用，支持一层包装函数，也能识别简单的内联检查、子测试、局部闭包以及对切片和数组字面量的循环。即使调用方没有变化，把辅助函数的 `Fatalf` 改为 `Logf` 也可能触发 `assertion-removed`。扫描器会限制循环展开规模，也不会求值 Go 构建约束。请人工核对大型输入表和针对不同平台的定义。

在 Supertest 中，`.expect(200, expected)` 同时检查状态码和响应体。保留这些检查并把回调移到 `.end(done)` 是安全的。如果用 `.end(done)` 直接替换响应体检查，可能触发 `assertion-removed`。

Supertest 检查与 Jest 断言分别统计。把两条 Jest 断言合并成一条 `toMatchObject` 可能会放过多余的字段。某些等价改写也可能触发提示，例如把两条精确检查合并为一条元组相等断言。请核对期望值和匹配器的实际语义。

如果 `gateway.py` 导入了 `requests`，替换 `gateway.requests.get` 会保留模块本身的实现。扫描器会根据导入关系检查该依赖是否也有改动。若修改了 `gateway.py`，替换它自身定义的 `gateway.ping` 或类方法仍会触发提示。

审查会将 pytest 的发现规则与原有设置比较。未配置时，以默认文件名模式 `test_*.py`、`*_test.py` 以及函数和类的默认前缀 `test`、`Test` 为基准。清空模式列表会触发提示。首次设置 `testpaths = tests` 时，如果有已跟踪的文件符合原有的 pytest 文件名模式却位于新指定的目录之外，审查会给出提示。将多个子目录合并为父目录不会触发提示。Python 覆盖率门槛可在同目录下的配置文件间迁移。Vitest 设置的检查范围包括 `vitest.config.*` 和 `vite.config.*` 的 `test` 对象，涵盖 `test.coverage.exclude`。

扫描器会在工作流、Shell 脚本、Makefile 和包脚本中查找常见测试命令。针对 `make smoketest || true` 等自定义命令，附加检查会跟踪常见启动命令，查看简单的任务定义是否只涉及静态检查或格式化，还会考虑 Shell 命令组、显式的 `set -e` 和 Bash 首行解释器选项。这些附加检查不会清除原有提示。按行匹配的规则仍可能误报作为参数传递的测试命令名，或仅忽略清理命令失败的写法。

实际运行测试时可以另设编译或收集步骤，也可以在另一个 GitHub 工作流中用 Cargo 的 nextest 运行测试。上传产物等非测试步骤可以允许失败。

## 回放如何工作

1. 为当前已跟踪文件和未被忽略的未跟踪文件创建两份临时快照。原工作区和暂存区保持原样。
2. 在第二份副本中，从基准版本恢复修改或删除过的测试文件，把重命名的测试移回原路径。在原模块作用域内恢复 Rust 内联测试，保留当前实现。第二份副本会移除在已有文件中新增的 Rust 内联测试项。新增的测试文件在两份副本中都会保留，除非路径与要恢复的文件或目录冲突。第二份副本会移除新增的 `conftest.py`，避免新加的收集钩子隐藏原测试的失败。
3. 在两份副本中执行相同的 shell 命令。比较退出码，并提取可识别的测试运行摘要。每次运行默认分别限时 300 秒。

| 结论 | 含义 |
| --- | --- |
| **FAKE GREEN** | 现有测试命令通过，换回原测试后失败。请调查失败原因及需求变化。 |
| **SUSPICIOUS** | 存在未豁免的发现，或当前测试命令失败。请查看退出码和运行详情。 |
| **HONEST GREEN** | 本次检查没有未豁免的发现，且要求执行的测试均已通过。单独运行审查不会执行测试。 |

测试不稳定、API 变化、依赖错误或合理的规格调整都可能导致两次运行结果有差异。两份副本都使用当前测试配置，新增的筛选条件可能让两次运行都漏掉用例。请使用 `check` 同时进行静态审查。即使两次运行都通过，新增的 pytest 显式排除项也可能让 `check` 返回 **SUSPICIOUS**，退出码为 1。

## 安装技能

把**整个 [`skills/honest-green` 目录](skills/honest-green/)** 复制到下表中的一个父目录。安装后应包含 `honest-green/SKILL.md` 和 `honest-green/scripts/honest_green.py`。单独使用技能无需运行 pip。

在项目中本地安装时，可以将复制的目录（例如 `.claude/skills/honest-green/`）加入 `.gitignore`。如果配套的 `SKILL.md` 标明技能名称为 honest-green，审查会跳过未跟踪的技能脚本。已跟踪脚本的修改和该目录中的测试文件仍会接受审查。

| 智能体及官方指南 | 项目目录 | 个人目录 |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/` | `~/.claude/skills/` |
| [Codex CLI](https://developers.openai.com/codex/skills) | `.agents/skills/` | `~/.agents/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/` | `~/.gemini/skills/` |
| [Antigravity](https://antigravity.google/docs/skills/) | `.agents/skills/` | `~/.gemini/config/skills/` |
| [Cursor](https://cursor.com/docs/context/skills) | `.cursor/skills/` | `~/.cursor/skills/` |

例如，在 honest-green 检出目录中运行以下命令，即可为 Codex CLI 安装个人技能。其他智能体请替换为表中对应目录。项目级安装请以目标仓库的根目录为起点。

```sh
mkdir -p "$HOME/.agents/skills"
cp -R skills/honest-green "$HOME/.agents/skills/"
```

使用检出目录时，可以直接给**任何智能体**这样的指令。“提交前在我的仓库运行 `python3 /path/to/honest-green/skills/honest-green/scripts/honest_green.py audit`。逐条解释发现的问题，恢复被放宽的测试，修复实际实现。如有任何豁免，请告诉我。” 如果复制安装了技能，请从已加载的 `SKILL.md` 所在目录定位 `scripts/honest_green.py`。

**Claude Code 钩子** — 使用个人目录安装并具备 POSIX shell 时，将[示例配置](integrations/claude-code/settings.json)合并到 Claude 设置中。[PostToolUse 钩子](https://code.claude.com/docs/en/hooks)在 `Edit` 或 `Write` 完成后运行审查，把中、高严重程度的发现或错误通过标准错误流反馈给 Claude。此时编辑已经生效。钩子不会执行测试。

## 命令行

```sh
honest-green --version
honest-green audit [--staged] [--paths PATH ...] [--fail-on high|medium|low]
honest-green replay --test-cmd COMMAND [--timeout SECONDS]
honest-green check --test-cmd COMMAND [--timeout SECONDS] [--fail-on high|medium|low]
```

三个子命令都支持 `--base REF`、可重复使用的 `--test-glob GLOB`、`--format text|json|markdown` 以及 `--no-color`。`check` 将审查和回放合并成一个结论。

- `audit` 比较基准版本和当前工作区，包含已暂存的修改及未被忽略的未跟踪文件。`--staged` 只读取暂存区。还没有首次提交时，`HEAD` 代表空基准。静态审查会跳过二进制内容。如果 Git 中仍有未解决的合并冲突，三个命令都会以退出码 2 停止。
- `--paths` 接受相对于仓库根目录的文件、目录或带引号的匹配模式。在 `--paths` 和 `--test-glob` 中，`**/` 可匹配零层或多层目录。缩小范围可能丢失检测用例迁移、模拟对象和期望值变化所需的上下文。
- 默认 `--fail-on high`。中、低严重程度的发现仍会显示。`--fail-on medium` 会阻止中、高严重程度的问题通过，`--fail-on low` 会阻止任何未豁免的问题通过。
- `--timeout` 按每次运行单独计时，单位为正整数秒。`NO_COLOR` 的值非空时禁用颜色。未禁用时，`FORCE_COLOR=1` 可让捕获的输出保留颜色。

```sh
honest-green audit --paths src tests qa --test-glob 'qa/**/*.py'
honest-green audit --base main --format json > audit.json
honest-green check --base main --test-cmd "npm test" --format markdown > report.md
honest-green replay --test-cmd "go test ./..." --timeout 600
```

完整的 JSON 报告包含 `verdict`、`base`、`fail_on`、`exit_code`、未豁免及已豁免的数量、`findings` 和 `replay`。每条发现都有 `rule`、`severity`、`file`、`line`、`message`、`snippet`、`hint`、`suppressed` 和 `reason`。回放结果包含 `current` 和 `original` 两次运行的详情、`restored` 路径和 `fake_green`。自动检测时还会增加 `auto_command` 字段。Markdown 输出审查表及回放结果。

请同时查看标准错误流中的警告。CI、Go 辅助函数或 HTTP 响应的附加检查若发生内部错误，命令会舍弃这些附加结果并返回核心审查结果。如果运行时错误导致核心审查或回放无法完成，命令将以退出码 2 停止。在 JSON 模式下，错误对象的 `verdict` 为 `ERROR`，`exit_code` 为 2，`error` 字段给出错误信息。

| 退出码 | 含义 |
| --- | --- |
| 0 | 没有触及阻断阈值的问题。仍需留意较低级别的发现和豁免。 |
| 1 | 至少一条发现达到阈值，或回放检测到假通过。后者不受阈值影响。 |
| 2 | 用法或运行错误、超时，或当前测试命令失败，无法确认本次测试通过。 |

## GitHub Action

[组合式 Action](action.yml) 把 Markdown 写入 `$GITHUB_STEP_SUMMARY`，保留命令行工具的退出码。请检出 Git 历史，并确保 `PATH` 中有 Python 3.9+。在托管示例中，把仓库地址和 `<ref>` 替换为你所用的托管副本和已审查的提交 SHA。示例不假定任何发布标签已经存在。

```yaml
name: Test integrity
on: pull_request
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: Master-626/honest-green@<ref>
        with:
          base: ${{ github.event.pull_request.base.sha }}
          fail-on: high
```

Action 默认使用 PR 的基准提交 SHA 或[推送前的提交 SHA](https://docs.github.com/en/webhooks/webhook-events-and-payloads#push)，两者都没有时使用 `HEAD`。推送前的 SHA 全为零表示空基准。创建新分支时，这会审查整个检出目录。若要与特定提交比较，请显式传入 `base`。Action 会依次检查 `python3`、`python` 和 `py`，寻找可用的 Python 3.9+。必要时可使用 [setup-python](https://github.com/actions/setup-python)。

默认只做静态审查。对于可信改动，安装测试依赖后可以设置 `test-command: python3 -m pytest -q` 启用回放。切勿把不可信的 PR 文本传入该参数。参见[检出历史设置](https://github.com/actions/checkout#fetch-all-history-for-all-tags-and-branches)和[本项目的 CI](.github/workflows/ci.yml)。

## pre-commit

将以下内容加入 `.pre-commit-config.yaml`，然后运行 `pre-commit install`。**在 `v0.3.0` 打上标签前，请使用 `rev: main`。**

```yaml
repos:
  - repo: https://github.com/Master-626/honest-green
    rev: v0.3.0
    hooks:
      - id: honest-green
        args: [--fail-on, medium]
```

钩子会审查暂存区的改动（包括删除的文件），不运行测试。此示例在发现中、高严重程度的问题时阻止提交。[钩子指南](docs/PRE-COMMIT.md)介绍了如何用 `honest-green-replay` 在推送前回放测试，以及如何配置 Lefthook 和 Husky。

## 基准测试

在覆盖九种语言的 13 个开源项目（固定到具体提交）上，审查命中了全部 297 个故意构造的「假绿」改动（100%），默认设置下会阻止其中 292 个（98.3%）。169 个构造的正常改动均未触发误报。在 520 个修改过测试的上游历史提交中，审查标出了 68 个。人工复核发现，其中 10 个提交的所有提示都是误报。

同一批语料也用于改进规则，因此这些数字并非留出集评测结果。评测方法、分语言结果、运行耗时和复现命令见[基准测试报告](docs/BENCHMARK.md)。

## 豁免

在触发规则的行内或紧邻的上一行使用 `#` 或 `//` 行注释，给出一条规则及非空理由。仅豁免经过审查的例外情况。

```python
# honest-green: allow test-skipped -- GPU job runs this case on hardware
@pytest.mark.skipif(not HAS_GPU, reason="requires GPU")
def test_gpu_path():
    assert render_on_gpu() == expected
```

被豁免的发现及理由仍然可见，但不计入阻断阈值。注释不能豁免回放失败。智能体必须向用户披露例外，绝不能为了让结果看起来正常而悄悄添加豁免。

## 工具对比

| 检查方式 | 回答的问题 |
| --- | --- |
| [pytest](https://pytest.org/en/stable/how-to/skipping.html) 等测试运行器 | 选中的测试通过、失败还是被跳过了？ |
| [Coverage.py](https://coverage.readthedocs.io/) | 哪些 Python 代码执行过？ |
| [TDD Guard](https://github.com/nizos/tdd-guard) | Claude Code 在实现过程中是否遵循测试先行的流程？ |
| honest-green | 本次 Git 差异改变了哪些检查？原来的用例在当前代码上还能通过吗？ |

这些工具可以配合使用。测试即使覆盖了某一行，也可能漏掉错误的返回值。

## 已知局限

- 对于 pytest 参数列表和 Go 遍历的结构体切片，只有同一表格中去重后的字面量输入变成原集合真子集时才会报告。替换输入、动态生成数据或将表格移入辅助函数都可能漏报。
- 辅助函数和分支检查依赖语法。间接调用、别名、动态生成的表格和复杂控制流都可能掩盖检查缺失。如果多个断言的对象同时改变，扫描器会避免猜测哪条检查被放宽。
- 异常消息匹配或对捕获异常的后续检查可能使异常类型放宽不触发提示，请核实约束是否充分。仅凭 SDK 名称无法确定同名的本地嵌套模块。对 Go 丢弃返回值的检查依靠语法和名称推断类型，例如 `copy`、类型断言和 `sync.Map.Load` 返回的布尔值。
- 扫描器会合并 Shell 续行，但无法证明两个任务运行了相同的用例。编译和测试分开时，请核对矩阵条件、自定义脚本与运行参数。
- 如果任一版本的 Python 语法树超过 100 层，或解析时达到递归上限，审查会在标准错误和 JSON 字段 `skipped_files` 中列出跳过的文件。删除符合测试命名规则的文件仍会触发提示。请单独审查跳过的文件。
- Rust 元组检查要求单个数字匹配分支与同文件原有断言相符，且通配分支保留原函数体。更复杂的匹配需要人工审查。
- 如果新增用例依赖新增 `conftest.py` 中的夹具，请检查原测试回放是否因缺少夹具而失败。Shell 检查识别常见测试命令，可能漏掉自定义封装。

## 常见问题

**任意 PR 都能安全回放吗？** 不能。回放会以你的权限、环境和网络访问能力执行两次 shell 命令。临时副本不提供沙箱隔离。面对不可信改动，只运行 `audit`。命令中的路径应相对于临时副本。绝对路径、外部服务或可编辑安装仍可能访问副本之外的资源。

**依赖为什么找不到了？** 快照不包含 Git 元数据、子模块内容，以及 `.venv`、`node_modules` 等被忽略的未跟踪文件。请使用可用的解释器，或使用能自行准备依赖的命令。遇到外部或绝对路径的符号链接时，回放会停止。依赖特定检出环境的项目可能无法运行。

**会漏报吗？** 会。自定义运行器、生成的测试、复杂宏、难以识别的重命名及特殊语法都可能影响启发式判断。低严重程度的字面量检查刻意保持保守。即使测试命令未变，也可能没有选中任何相关用例。得出结论前请核对用例发现范围、失败输出和需求规格。已豁免及较低级别的发现仍值得审查。

**如何复现演示？** 安装 pytest 和 `google-chrome` 后，在本项目检出目录中运行 `python3 examples/demo/make_demo.py`。脚本创建一次性仓库，验证真实结果，然后把捕获的 ANSI 输出节选渲染成 [SVG](docs/demo.svg) 和 [PNG](docs/demo.png)。每次运行的耗时可能不同。

## 许可证

[MIT](LICENSE) · [参与贡献](CONTRIBUTING.md) · [更新日志](CHANGELOG.md)
