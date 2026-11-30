# 楠屾敹璁板綍

骞冲彴鎸?[DESIGN.md](DESIGN.md) 钀藉湴鍚庣殑瀹炴祴缁撴灉銆?

## 鐜

| 椤?| 鍊?|
|---|---|
| 骞冲彴 | Windows锛孭ython 3.13.0 |
| 妗嗘灦 | deepagents 0.7.43 / langchain 1.5.2 / langgraph 1.2.24 |
| 妯″瀷 | `deepseek-v4.1-flash-1017-cyber` @ `https://api.mooko.ai/v1` |
| 宸ュ叿 | 11 涓?Python 鑴氭湰宸ュ叿锛岀敱 harness 瑙ｉ噴鍣ㄧ洿鎺ュ惎鍔紝鏃犵紪璇戞楠?|

## 娴嬭瘯

```
170 涓敤渚嬶紝鍏ㄩ儴閫氳繃
  绂荤嚎 166锛歝ontracts 15 / registry 13 / process 14 / script_tools 13 / tools 21
            workorder 12 / streaming 13 / events_config 17 / app 16
            robustness 12 / tool_chain 15 / extensibility 5
  鐪熷疄妯″瀷 4锛歩ntake 杩介棶銆乮ntake 鍙戝竷銆乨ev 鍏ㄦ祦绋嬨€佹柇鐐圭画璺?
```

## 鐪熷疄 ARXML

`plugins/autosar/data/real/` 鍏?100 涓?ARXML锛屾潵婧愶細

| 浠撳簱 | 鏂囦欢鏁?| 鐗瑰緛 |
|---|---|---|
| `DD-Silence/Autosar-Configurator` | 62 | ArcCore 宸ョ▼锛屽惈 `VCUEcuConfiguration.arxml`锛? 妯″潡 / 173 瀹瑰櫒 / 592 鍙傛暟锛夈€丆om/Dcm/Os BSWMD |
| `cogu/autosar` | 38 | SWC 绀轰緥锛屽惈 ReceiverComponent / SenderComponent 涓庣鍙ｅ畾涔?|

## 浜旀潯涓氬姟娴佺▼

姣忔潯閮界敤**鐪熷疄妯″瀷**璺戝埌搴曪紝宸ヤ綔娴佹鏁般€乪xe 绉嶇被銆佷骇鐗╀紶閫掑涓嬶細

| 宸ヤ綔娴?| 姝ユ暟 | 涓嶅悓宸ュ叿 | 浜х墿浣滀负涓嬩竴姝ヨ緭鍏?|
|---|---|---|---|
| `flow_ecuc_baseline` | 13 | 11 | 32 |
| `flow_com_defs` | 12 | 11 | 30 |
| `flow_receiver_swc` | 14 | 11 | 33 |
| `flow_sender_swc` | 14 | 11 | 33 |
| `flow_dcm_os` | 14 | 10 | 36 |

楠屾敹鑴氭湰锛歚.venv\Scripts\python -m tools.platform_check`

```
[1/5] flow_ecuc_baseline code=0 167s done=13/13
[2/5] flow_com_defs      code=0  14s done=13/13
[3/5] flow_receiver_swc  code=0  99s done=13/13
[4/5] flow_sender_swc    code=0  61s done=13/13
[5/5] flow_dcm_os        code=0  45s done=13/13
PASSED 5/5
```

鍗曞伐浣滄祦鐨勬ā鍨嬭皟鐢ㄩ噺锛?75k 杈撳叆 / 17k 杈撳嚭 token銆?

## 纭害鏉熷疄娴?

| 绾︽潫 | 楠岃瘉鏂瑰紡 |
|---|---|
| 鍙毚闇蹭笅涓€姝?| `test_visible_tools_exposes_single_step`銆乣test_workflow_with_ten_steps_still_exposes_one_tool` |
| 涓嶈兘璺虫 | `test_cannot_skip_step`锛堣繑鍥?`blocked` 涓庤秺鐣屾彁绀猴級 |
| 涓嶈兘鍥為€€ | `test_cannot_go_back_after_completion` |
| 浜х墿缂哄け涓嶆帹杩?| `test_missing_product_blocks_progress` |
| 姝ラ鍙傛暟鐢变唬鐮佸浐瀹?| `test_step_args_override_model_values`锛堟ā鍨嬫敼璺緞鏃犳晥锛?|
| 鍚屽悕 exe 鍑虹幇涓ゆ | `test_same_exe_twice_gets_distinct_step_tools`锛坕ndex / baseline_index锛?|
| 鏂偣缁窇 | `test_tracker_persists_and_resumes` 涓庣湡瀹炴ā鍨?`test_resumed_run_keeps_completed_steps` |

## 寮傚父鐢ㄤ緥

`test_tool_chain.py` 涓?`test_robustness.py` 瑕嗙洊锛氬潖 XML銆佺己澶辫緭鍏ャ€佷涪寮冩ā鍧楄繃婊ゃ€?
绌洪厤缃€佸ご鏂囦欢娴偣銆佺己 include guard銆佺己澶变骇鐗┿€佹崯鍧?JSON銆佺己澶?exe銆佽秴鏃躲€?
闈炴硶 import銆佸苟鍙戝彂甯冦€乁nicode 涓庤秴闀垮弬鏁般€佸甫绌烘牸璺緞銆佷骇鐗╄秺鐣屻€?

## 宸茬煡鐜浜嬮」

- Windows 蹇呴』 `PYTHONUTF8=1`锛沗__main__.py` 宸茶缃紝鍚﹀垯涓枃鍙?`cp936` 涔辩爜
- 鍑虹綉闇€浠ｇ悊鏃惰 `HARNESS_HTTP_PROXY`锛屾湭璁惧垯璇荤郴缁熶唬鐞嗭紱绔偣涓㈠寘鐢?`RetryingTransport` 閲嶈瘯
- 宸ュ叿鏄?Python 鑴氭湰锛岃窡闅忚繍琛?harness 鐨勮В閲婂櫒锛涢渶瑕佺嫭绔嬭В閲婂櫒鏃惰 `HARNESS_PYTHON`
