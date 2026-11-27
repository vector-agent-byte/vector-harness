"""默认工具：读文件、改文件、写文件、在工作目录里跑命令，以及文件搜索、内容搜索、
网页请求、网页搜索、向用户提问、任务追踪和四则运算。

这里的"默认"指不依赖任何模式就能使用，只靠 root 或什么都不靠。模式自己
长出来的工具（read_skill、remember、delegate、update_todos、
submit_verdict）留在 patterns/ 各自的文件里：它们要读该模式的状态，
搬进来就得让 tools 反过来导入 patterns，而这条方向由
tests/test_import_boundary.py 禁止。新增通用能力放这里，新增模式放那边。

工具清单（对应 OpenClacky 16 核心工具）：
  read_file       -- 按窗口读文件（ReadFile）
  edit_file       -- 精确字符串替换（EditFile）
  write_file      -- 整体写入/覆盖（WriteFile）         对应 OpenClacky write
  shell           -- 执行 shell 命令（Shell）           对应 OpenClacky terminal
  glob            -- 按 glob 模式找文件（Glob）
  grep            -- 正则搜索文件内容（Grep）
  ask_user        -- 向用户提问（AskUser）
  todo_manager    -- 多步任务追踪（TodoManager）
  web_fetch       -- HTTP 请求网页（WebFetch）
  web_search      -- DuckDuckGo/Bing 搜索（WebSearch）
  calculator      -- 算术表达式（Calculator）
  read_session_history -- 查看会话历史（ReadSessionHistory）

安全模块（非工具，供 Shell 内部调用）：
  security        -- Shell 预执行安全层（CommandBlocked, make_safe）
                     参考 OpenClacky security.rb，阻断 eval/exec/pipe-to-sh/
                     curl|bash/凭据路径写入，重写危险命令。
"""
