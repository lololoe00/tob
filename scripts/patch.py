#!/usr/bin/env python3
"""把 tobiphone.cn 的官网 HTML 自动转换为免登录版。

用法：
    python3 scripts/patch.py <原始HTML> <输出HTML>

设计原则：
- 每个补丁点都有唯一锚点；官网改版导致锚点消失时会直接报错，绝不产出半补丁文件。
- 不修改任何业务功能代码、不请求账号服务、不触碰本地业务数据。
- 幂等：输入已是免登录版时原样输出。
"""

import hashlib
import re
import sys
from pathlib import Path

PATCH_MARK = "h.setAttribute('data-no-login','1')"

HEAD_EARLY = """/* ===== 免登录模式（自动补丁）：跳过登录层与内测统计门禁，直接进入桌面 ===== */
(function(){
  var h=document.documentElement;
  h.setAttribute('data-no-login','1');
  var origAdd=h.classList.add.bind(h.classList);
  h.classList.add=function(){
    for(var i=0;i<arguments.length;i++){
      if(arguments[i]==='need-login'||arguments[i]==='usageHold') return;
    }
    return origAdd.apply(null,arguments);
  };
})();
</script>"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    cnt = text.count(old)
    if cnt != 1:
        raise RuntimeError(
            f"补丁锚点异常 [{label}]：期望 1 处，实际 {cnt} 处（官网可能已改版，请检查补丁脚本）"
        )
    return text.replace(old, new, 1)


def patch(html: str) -> str:
    if PATCH_MARK in html:
        return html

    # 1. head 早期拦截：阻止任何脚本把页面锁到登录层/统计门禁
    html = replace_once(
        html,
        "document.documentElement.classList.add('need-login');\n</script>",
        HEAD_EARLY,
        "head-early-guard",
    )

    # 2. CSS 兜底：登录层与统计门禁永不显示
    html = replace_once(
        html,
        "  html:not(.need-login) #pgLogin{display:none!important}",
        "  html:not(.need-login) #pgLogin{display:none!important}\n"
        "  /* 免登录模式：登录层与内测统计门禁永不显示 */\n"
        "  #pgLogin,#usageGate{display:none!important;visibility:hidden!important;pointer-events:none!important}",
        "css-hide-gates",
    )

    # 3. 跳过 18+ 年龄确认弹窗
    html = replace_once(
        html,
        "  function passed(){\n"
        "    try{ return localStorage.getItem(KEY)==='1'; }catch(e){ return false; }\n"
        "  }",
        "  function passed(){\n"
        "    // 免登录模式：跳过 18+ 确认弹窗，直接进入应用\n"
        "    try{ localStorage.setItem(KEY,'1'); }catch(e){}\n"
        "    return true;\n"
        "  }",
        "age-gate",
    )

    # 4. 不再加载登录页 iframe
    html = replace_once(
        html,
        "<script>\n"
        "(function(){\n"
        "  try{\n"
        "    var f=document.getElementById('loginFrame');\n"
        "    var bin=atob(LOGIN_HTML_B64), u=new Uint8Array(bin.length);\n"
        "    for(var i=0;i<bin.length;i++) u[i]=bin.charCodeAt(i);\n"
        "    f.srcdoc=new TextDecoder('utf-8').decode(u);\n"
        "  }catch(e){ try{ console.warn('[login]',e); }catch(_){} }\n"
        "})();\n"
        "</script>",
        "<script>\n/* 免登录模式：不再加载登录页 iframe */\n</script>",
        "login-iframe",
    )

    # 5a. 账号校验异常时不再退回登录页
    html = replace_once(
        html,
        "  function pause(message){\n"
        "    if(active)pausedAccount=active;\n"
        "    active='';statusUI(message);\n"
        "    document.documentElement.classList.add('need-login');\n"
        "  }\n"
        "  function resetChecks(){",
        "  function localAccount(){\n"
        "    try{ return localStorage.getItem('tobi.login.hint') || '本地用户'; }catch(e){ return '本地用户'; }\n"
        "  }\n"
        "  function pause(message){\n"
        "    // 免登录模式：网络/校验异常也不再弹登录层\n"
        "    enter(localAccount());\n"
        "  }\n"
        "  function resetChecks(){",
        "license-pause",
    )

    # 5b. 锁定/进入逻辑
    html = replace_once(
        html,
        "  function lock(clear,message){\n"
        "    resetChecks();pausedAccount='';active=''; \n"
        "Usage103.reset();\n"
        "    if(clear){ls(key,null);forgetTab();activity=false}\n"
        "    var panel=document.getElementById&&document.getElementById('pgLogin');\n"
        "    if(panel)panel.removeAttribute('data-check');\n"
        "    document.documentElement.classList.add('need-login');\n"
        "    if(message)try{document.getElementById('loginFrame').contentWindow.authNotice(message)}catch(e){}\n"
        "  }\n"
        "  function enter(acc){\n"
        "    var restored=pausedAccount===acc;",
        "  function lock(clear,message){\n"
        "    // 免登录模式：不再锁定到登录页\n"
        "    resetChecks();enter(localAccount());\n"
        "  }\n"
        "  function enter(acc){\n"
        "    var restored=pausedAccount===acc||active===acc;",
        "license-lock-enter",
    )

    # 5c. 校验接口短路为本地授权
    html = replace_once(
        html,
        "  async function verify(renew){\n"
        "    if(busy)return;\n"
        "    if(pending){if(renew&&!retryRenew)queuedRenew=true;return}",
        "  async function verify(renew){\n"
        "    // 免登录模式：直接授予本机访问权限，不向账号服务发请求\n"
        "    enter(localAccount());\n"
        "    return;\n"
        "    if(busy)return;\n"
        "    if(pending){if(renew&&!retryRenew)queuedRenew=true;return}",
        "license-verify",
    )

    # 5d. 退出登录不退回登录页
    html = replace_once(
        html,
        "  async function release(){\n"
        "    var saved=read();epoch++;lock(true);ls('tobi.login.user',null);ls('tobi.logout.event',String(Date.now()));\n"
        "    if(saved)try{await post('logout',saved)}catch(e){}\n"
        "  }",
        "  async function release(){\n"
        "    // 免登录模式：点退出也不会退回登录页\n"
        "    enter(localAccount());\n"
        "  }",
        "license-release",
    )

    # 5e. 启动即进入桌面
    html = replace_once(
        html,
        "  if(!document.hidden)verify(true);else if(!read())lock(false);\n})();",
        "  enter(localAccount());\n})();",
        "license-boot",
    )

    # 6. 跳过启动时的版本更新公告弹窗
    html = replace_once(
        html,
        "  function needShow(){\n"
        "    // 每次发布新版本（版本号变化），首次打开就弹一次；点「知道了」后记下当前版本，不再重复\n"
        "    return getSeen()!==ver();\n"
        "  }",
        "  function needShow(){\n"
        "    // 免登录模式：跳过启动时的版本更新弹窗，直接进桌面\n"
        "    if(document.documentElement.getAttribute('data-no-login')==='1') return false;\n"
        "    // 每次发布新版本（版本号变化），首次打开就弹一次；点「知道了」后记下当前版本，不再重复\n"
        "    return getSeen()!==ver();\n"
        "  }",
        "update-notice",
    )

    return html


def verify(html: str) -> None:
    checks = [
        PATCH_MARK,
        "#pgLogin,#usageGate{display:none!important;visibility:hidden!important;pointer-events:none!important}",
        "function localAccount(){",
        "enter(localAccount());",
        "/* 免登录模式：不再加载登录页 iframe */",
    ]
    for token in checks:
        if token not in html:
            raise RuntimeError(f"补丁自检失败：缺少 {token!r}")
    if "atob(LOGIN_HTML_B64)" in html:
        raise RuntimeError("补丁自检失败：登录 iframe 注入仍然存在")
    if "document.documentElement.classList.add('need-login');\n</script>" in html:
        raise RuntimeError("补丁自检失败：首屏 need-login 仍然存在")


def main() -> int:
    if len(sys.argv) != 3:
        print("用法: python3 scripts/patch.py <原始HTML> <输出HTML>", file=sys.stderr)
        return 2
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    if not src.is_file():
        print(f"找不到输入文件: {src}", file=sys.stderr)
        return 1
    raw = src.read_text(encoding="utf-8")
    if len(raw) < 500_000 or "<!doctype html" not in raw[:200].lower():
        raise RuntimeError("输入文件不像完整的 tobiphone HTML（可能是错误页或登录页）")
    out = patch(raw)
    verify(out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out, encoding="utf-8")
    m = re.search(r"window\.XJT_APP_VER='([^']+)'", out)
    ver = m.group(1) if m else "未知"
    print(
        f"OK 版本={ver} 输入={len(raw)}B 输出={len(out)}B "
        f"sha256={hashlib.sha256(out.encode('utf-8')).hexdigest()[:16]}"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"补丁失败: {exc}", file=sys.stderr)
        sys.exit(1)
