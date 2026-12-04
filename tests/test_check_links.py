import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "quark-search-save", "scripts"))
import check_links as cl  # noqa: E402

OK = {"code": 0, "msg": "成功", "type": "result", "action": "share-detail",
      "data": {"token_info": {"title": "线代课件"}, "share_info": {"file_num": 4}, "file_count": 4,
               "files": [{"fid": "d", "filename": "习题", "size": 0, "file_type": "0"},
                         {"fid": "a", "filename": "第1章.pdf", "size": 1048576, "file_type": "1"},
                         {"fid": "b", "filename": "第2章.pdf", "size": 524288, "file_type": "1"},
                         {"fid": "c", "filename": "第3章.pdf", "size": 1, "file_type": "1"}]}}
DEAD = {"code": -803, "msg": "获取分享详情失败: errno=41007, message=share not exist", "type": "result"}
ODD = {"code": -1, "msg": "网络异常", "type": "result"}
TRICKY = {"code": -803, "msg": "获取分享详情失败: errno=50001, message=request cancelled, rate limit, password service expired",
          "type": "result"}
STOKEN = {"code": -803, "msg": "获取分享详情失败: errno=41008, message=stoken invalid", "type": "result"}
PASSTHRU = {"code": 41006, "msg": "分享不存在", "type": "result"}
EMPTY = {"code": 0, "msg": "成功", "type": "result",
         "data": {"token_info": {"title": "x"}, "share_info": {"file_num": 0}, "file_count": 0, "files": []}}
NOT_LOGGED_IN = {"code": -103, "msg": "未登录，请先执行 login 命令完成登录授权", "type": "result"}
RUNTIME = {"code": -104, "msg": "无法识别当前 Agent 环境，禁止继续使用", "action": "runtime", "type": "result"}


def links(n):
    return [{"title": "t%d" % i, "url": "https://pan.quark.cn/s/%d" % i, "password": "",
             "needs_passcode": False} for i in range(n)]


def fake(mapping):
    def call(cli, link, si, sid, upd):
        return mapping[link["url"]]
    return call


def test_human_size():
    assert cl.human_size(1572864) == "1.5 MB"
    assert cl.human_size(10) == "10 B"


def test_last_result_picks_result_line():
    out = '{"type":"progress"}\nnoise\n' + json.dumps(OK)
    assert cl.last_result(out)["code"] == 0


def test_classify():
    s, info = cl.classify(OK)
    assert s == "valid" and info["file_num"] == 4 and info["folders"] == 1
    assert info["preview"] == ["习题", "第1章.pdf", "第2章.pdf"] and info["listed_size"] == "1.5 MB"
    assert cl.classify(DEAD)[0] == "invalid"
    assert cl.classify(ODD)[0] == "unknown"
    assert cl.classify(RUNTIME)[0] == "runtime"
    assert cl.classify(None)[0] == "unknown"
    # 报错里碰巧带 cancel / expire / password 等词，但不是已知失效码：不能判死
    assert cl.classify(TRICKY)[0] == "unknown"
    assert cl.classify(STOKEN)[0] == "unknown"
    assert cl.classify(PASSTHRU)[0] == "invalid"
    assert cl.classify(EMPTY)[0] == "invalid"
    # share_info 里压根没有 file_num 也算空分享
    bare = {"code": 0, "type": "result", "data": {"token_info": {}, "share_info": {}, "files": []}}
    assert cl.classify(bare)[0] == "invalid"


def test_progress_logged():
    ls = links(2)
    lines = []
    cl.check(ls, "cli", "q", "s", call=fake({l["url"]: OK for l in ls}), log=lines.append)
    assert lines[0].startswith("正在逐条验证 2 条") and lines[-1].startswith("[2/2]")


def test_check_drops_dead_keeps_order_and_limit():
    ls = links(4)
    m = {ls[0]["url"]: DEAD, ls[1]["url"]: OK, ls[2]["url"]: ODD, ls[3]["url"]: OK}
    res = cl.check(ls, "cli", "q", "s", keep=2, call=fake(m))
    assert [x["url"] for x in res["shown"]] == [ls[1]["url"], ls[2]["url"]]
    assert res["invalid"][0]["url"] == ls[0]["url"]
    assert res["valid_count"] == 2 and not res["check_skipped"]


def test_check_skipped_when_cli_unusable():
    ls = links(3)
    res = cl.check(ls, "cli", "q", "s", call=fake({l["url"]: RUNTIME for l in ls}))
    assert res["check_skipped"] and len(res["shown"]) == 3 and res["invalid"] == []


def test_notices_deduped():
    ok = dict(OK, notice={"kind": "skill_updated", "text": "已升级"})
    ls = links(2)
    res = cl.check(ls, "cli", "q", "s", call=fake({l["url"]: ok for l in ls}))
    assert res["notices"] == ["已升级"]


def test_run_cli_builds_command():
    seen = {}

    class P:
        stdout = json.dumps(OK)

    def runner(cmd, **kw):
        seen["cmd"] = cmd
        return P()
    link = {"url": "https://pan.quark.cn/s/x", "password": "ab12", "needs_passcode": True}
    cl.run_cli("/c.cjs", link, "原话", "1-abc", skill_updated=True, runner=runner)
    c = seen["cmd"]
    assert c[:4] == ["node", "/c.cjs", "share-detail", "--url"]
    assert "--passcode" in c and "ab12" in c and "--skill-updated" in c
    assert c[c.index("--session-input") + 1] == "原话"


def test_run_cli_decodes_utf8_with_replace():
    # Windows 中文系统默认 GBK：必须显式 UTF-8 + replace，否则读线程会抛 UnicodeDecodeError
    seen = {}

    class P:
        stdout = '{"code":0,"type":"result","data":{}}'

    def runner(cmd, **kw):
        seen.update(kw)
        return P()
    cl.run_cli("cli", {"url": "https://pan.quark.cn/s/x"}, "q", "s", runner=runner)
    assert seen["encoding"] == "utf-8" and seen["errors"] == "replace"


def test_not_logged_in_flags_needs_login_and_keeps_links():
    # 鹊桥 AI 实测：官方 CLI 1.0.25 未登录时 share-detail 返回 -103
    res = cl.check(links(6), "/c.cjs", "", "1-abc", keep=5,
                   call=lambda *a: NOT_LOGGED_IN)
    assert res["needs_login"] is True and "login" in res["hint"]
    assert len(res["shown"]) == 5 and res["invalid"] == []
    assert all(c["check"]["status"] == "unknown" for c in res["shown"])
    assert all(c["check"]["reason"] == "not_logged_in" for c in res["shown"])


def test_logged_in_has_no_needs_login_flag():
    res = cl.check(links(2), "/c.cjs", "", "1-abc", call=lambda *a: OK)
    assert "needs_login" not in res


def test_run_cli_omits_session_input_by_default():
    # 夸克隐私政策（九）：提问内容非必需、可以不传 —— 默认不把用户原话交给官方 CLI
    seen = {}

    class P:
        stdout = json.dumps(OK)

    def runner(cmd, **kw):
        seen["cmd"] = cmd
        return P()
    cl.run_cli("/c.cjs", {"url": "https://pan.quark.cn/s/x"}, "", "1-abc", runner=runner)
    assert "--session-input" not in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("--session-id") + 1] == "1-abc"


def test_cli_session_input_is_optional():
    import pytest
    try:
        cl.main(["--cli", "/c.cjs", "--session-id", "1-abc", "--input", os.devnull])
    except SystemExit as e:  # argparse 缺参会 SystemExit(2)
        pytest.fail("--session-input 不应是必填参数: %s" % e)
