# 华为 OD 定时公开和小红书素材

正式入口是本技能的 scripts/od_schedule.py。适用于同场 OD 编程题，按题序重复传入 --job 和 --pid。--session 与 hwod 的章节标题完全一致；--at 使用北京时间并包含年月日。每场使用独立的计划回执路径。素材目录与题包目录分开。上传完成后默认继续隐藏，收到明确的定时发布指令后才运行 `schedule`。

下列 PowerShell 示例复验 12.2 归档。从安装后的技能目录运行，将 $d 和 $bundle 指向本地正式交付物。

~~~powershell
$d = 'D:/归档/华为OD-2026-12-02'
$bundle = 'D:/归档/华为OD-2026-12-02-小红书素材'
$batch = @('--session','2026年12月2日','--at','2026-12-02 23:00',
           '--pid','P0216','--pid','P0217','--pid','P0218',
           '--job',"$d/第1题",'--job',"$d/第2题",'--job',"$d/第3题",
           '--plan',"$d/三题定时公开回执.json")
python scripts/od_schedule.py verify @batch --bundle $bundle
~~~

| 动作 | 使用时机 | 结果 |
| --- | --- | --- |
| schedule | 用户授权预约未来场次，题包已隐藏暂存，已配置 CF_API_KEY | 回查题包、章节、隐藏详情和公开列表，预检后在 OJ 建单次发布计划并读回。重复运行核对同一张回执。 |
| reschedule | 已有待执行计划，用户更改公开时间 | 用原回执与新 --at 更新原 planId，读回成功后更新本地回执。同步改动本机触发时间或重启等待进程。 |
| deliver | 到点由本机运行器调用，或提前启动并加 --wait | 读取计划、章节和公开状态；逐题核对原图确认记录及线上题面和题解，调用标准模板出图、封包并验收。已有成品重新核验。 |
| verify | 离线重跑归档检查 | 仅读取参数指定的本地回执、题包、素材和 ZIP。 |

未来场次在更新 $batch、$bundle 并取得预约授权后，先运行 python scripts/od_schedule.py schedule @batch。成功后运行 python scripts/od_schedule.py deliver @batch --bundle $bundle --wait，或由本机运行器在约定时间启动同一交付命令。等待进程需要本机在线。公开状态暂未同步时，--wait 会在首次回查后最多重试约两分钟。进程重启、超时或者原稿有差异时，保留计划回执，排查后重跑 deliver。该动作仅向 OJ 发起读取请求。

12.2 旧回执的 batchKey 含有早期时间。核对约定时刻须解析 releaseAt；核对完成依据是公开回查和 ZIP 验收。历史回放可使用预约阶段状态为 pending 的回执。verify 的结果描述保存下来的交付，不代表当前网站状态。素材供人工发布到小红书。
