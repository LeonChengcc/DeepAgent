# AutoSAR CP Agent Harness

鎶?AutoSAR CP 鐨勫紑鍙戞椿鍔ㄤ氦缁?Agent 鎺ㄥ姩锛屼絾纭畾鎬х敱**浠ｇ爜灞傜殑绾︽潫浣撶郴**淇濊瘉锛屼笉渚濊禆妯″瀷鑷銆?

璁捐鏂囨。瑙?[DESIGN.md](docs/DESIGN.md)锛屼笂鎵嬩綋楠岃 [TRY_IT.md](docs/TRY_IT.md)銆?

## 纭畾鎬т粠鍝潵

| 鎵嬫 | 钀界偣 |
|---|---|
| 涓婁笅鏂囬殧绂?| `DevState` 閲屾病鏈?`messages`锛宒ev 鍙宸ュ崟 |
| 涓嶈兘璺虫 | 鍙毚闇蹭笅涓€涓湭瀹屾垚姝ラ鐨勫伐鍏?|
| 涓嶈兘鍥為€€ | 宸插畬鎴愮殑姝ラ宸ュ叿琚Щ闄?|
| 涓嶈兘鍋囧畬鎴?| 姝ラ浜х墿鐢变唬鐮佹鏌ワ紝鏂囦欢涓嶅湪灏变笉鎺ㄨ繘 |
| 鍙傛暟涓嶅彲绡℃敼 | 姝ラ鐨勫浐瀹氬弬鏁板啓鍦?workflow YAML锛屼唬鐮佸眰瑕嗙洊妯″瀷缁欑殑鍙傛暟 |
| 婧簮 | 宸ュ崟鍙涓嶆敼锛屼簨浠跺弻鍐?JSONL |

## 瀹夎

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env    # 濉叆 endpoint / key / 妯″瀷鍚?
```

宸ュ叿涓嶉渶瑕佺紪璇戙€俙tools/*.yaml` 閲岀殑 `exe` 鍙互鐩存帴鍐?Python 鑴氭湰锛坄scripts/xxx.py`锛夛紝
骞冲彴鐢ㄨ繍琛?harness 鐨勮В閲婂櫒鍚姩瀹冿紝涔熷彲浠ュ啓 `.exe` 鍘熺敓绋嬪簭锛屼袱绉嶆贩鐢ㄦ病鏈夊尯鍒€?
闇€瑕佹寚瀹氬埆鐨勮В閲婂櫒鏃惰 `HARNESS_PYTHON`銆?

## 浣跨敤

```powershell
# 浜や簰寮忥細榛樿瀵硅瘽 Agent锛?dev 鍒囨崲鍚?/run 鎺ㄨ繘宸ヤ綔娴?
.\.venv\Scripts\python -m harness --profile autosar --order WO-001

# 鍗曞彂
.\.venv\Scripts\python -m harness --mode chat --order WO-001 --message "鎶?in/a.arxml 鎶芥垚閰嶇疆澶村苟绛炬敹"
.\.venv\Scripts\python -m harness --mode dev  --order WO-001
.\.venv\Scripts\python -m harness --mode status --order WO-001

# 鍒楀嚭娉ㄥ唽琛?
.\.venv\Scripts\python -m harness --list
```

## 鐩綍

```
harness/            骞冲彴浠ｇ爜锛堜笉鍚笟鍔★級
  contracts.py        浜斾釜濂戠害鐨勬ā鍨嬩笌鏍￠獙
  registry.py         鎻掍欢鎵弿銆佹彃浠?璧勬簮瑙ｆ瀽銆佸紩鐢ㄦ牎楠?
  process.py          宸ュ叿鎵ц锛圥ython 鑴氭湰鎴栧師鐢?exe锛夈€佺紪鐮佸洖閫€銆佽繘绋嬫爲娓呯悊
  tools.py            宸ュ叿鏋勯€犮€佹楠ゅ畧鍗€佷骇鐗╂牎楠屻€乺un_python 娌欑
  events.py  render.py 娴佸紡浜嬩欢涓庣粓绔覆鏌?
  streaming.py        LangGraph 浜嬩欢娴?鈫?harness 浜嬩欢
  assembly.py         鍞竴 import deepagents 鐨勫湴鏂?
  app.py  __main__.py REPL銆佽矾鐢便€佸叆鍙?
  agents/             states / workorder / intake / dev / pair
plugins/autosar/    涓氬姟鎻掍欢锛?1 涓?Python 宸ュ叿銆? 鏉″伐浣滄祦銆? 涓妧鑳姐€? 涓彁绀鸿瘝
  scripts/            宸ュ叿瀹炵幇锛圷AML 閲岀殑 exe 鐩存帴鎸囧悜杩欓噷锛?
profiles/           Agent 瑁呴厤鏂规
tests/              浠ｇ爜娴嬭瘯銆佸姛鑳芥祴璇曘€佸紓甯哥敤渚嬨€佺湡瀹炴ā鍨嬫祴璇?
```

## 娴嬭瘯

```powershell
.\.venv\Scripts\python -m pytest tests -q                       # 鍏ㄩ儴 170 涓?
.\.venv\Scripts\python -m pytest tests -q -m "not model"       # 绂荤嚎 166 涓?
.\.venv\Scripts\python -m pytest tests -q -m model             # 鐪熷疄妯″瀷 4 涓?
.\.venv\Scripts\python -m tools.platform_check                 # 浜旀潯涓氬姟鍏ㄨ窇
```

`tests/test_tool_chain.py` 鐢?100 涓湡瀹?ARXML锛坄plugins/autosar/data/real/`锛夎窇瀹屾暣閾捐矾锛?
鍚?13 姝ュ叏娴佺▼涓?9 涓紓甯哥敤渚嬨€?

## 鎵╁睍

| 鎿嶄綔 | 鍋氭硶 | 骞冲彴鏀瑰姩 |
|---|---|---|
| 鍔犲伐鍏?| YAML 杩?`plugins/<p>/tools/` + exe 杩?`bin/` | 0 |
| 鍔犲伐浣滄祦 | YAML 杩?`plugins/<p>/workflows/` | 0 |
| 鍔犳妧鑳?| `plugins/<p>/skills/<name>/SKILL.md` | 0 |
| 鍔?Agent | 鏀?profile YAML | 0 |
| 鍔犱笟鍔″钩鍙?| 鏂版彃浠剁洰褰?+ 鏂?profile | 0 |

## 宸茬煡鐜瑕佹眰

- Windows 涓婂繀椤昏 `PYTHONUTF8=1`锛坄__main__.py` 宸茶缃級锛屽惁鍒欎腑鏂囪緭鍑哄彉 `cp936` 涔辩爜
- 鍑虹綉闇€瑕佷唬鐞嗘椂锛岃 `HARNESS_HTTP_PROXY`锛屾湭璁惧垯鍥炶惤绯荤粺浠ｇ悊
- 绔偣鏈変涪鍖呮椂 `assembly.RetryingTransport` 浼氶噸璇曪紝`HARNESS_MAX_RETRIES` 鎺у埗搴旂敤灞傞噸璇?
