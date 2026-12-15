# 开发期独立验证 V0.3

合成演示只用标准库。可在仓库根目录复跑。

```sh
.venv/bin/python -m unittest discover -s tests -p test_validation.py -v
.venv/bin/python -m unittest discover -s tests -p test_decision.py -v
.venv/bin/python -c 'import json; from quantlab.decision import demo; print(json.dumps(demo(), allow_nan=False))'
```

## 标签与信号时点

`expanding_splits(n, train_size=4, test_size=3, label_horizon=2)` 接收已经完全实现标签的样本数量 n。以决策日 i 开始的标签在 i+2 实现，末尾两个尚未实现的标签必须由调用者预先裁掉。区间左闭右开。第一折训练 [0,4)，清除 [4,6)，验证 [6,9)。下一折验证 [9,12)，训练扩大到 [0,7)。训练集最后一个标签的实现日严格早于验证起点。最后一折允许较短。验证决策日互不重复，多日收益仍可能自相关。

`audit_causality(signal, observations)` 审查单列、有限数值、确定性信号。函数每次接收元组，返回等长有限数值仓位。先重复完整运行，再对每个边界分别重跑历史前缀、双向改变下一个观测值、双向改变整个未来后缀，比较此前所有仓位。发现偏差立即返回原因与边界。短样本测试覆盖三点抽样会漏检的负位移和只有改变未来才显现的信号。即使通过，也不能据此排除输入字段已包含未来信息或访问外部状态。线性信号的全量审查耗时随样本量平方增长，适用于受控长度的独立回放。

## 统计口径与判定

`newey_west(returns, lags=L)` 估计单期算术均值的标准误。去均值后各滞后协方差统一除以样本数 n，滞后 k 的 Bartlett 权重为 1−k/(L+1)。零阶协方差加两倍加权滞后协方差之和，再除以 n 开方。无自由度修正。可与 [statsmodels 的 Bartlett 核及 HAC 实现](https://www.statsmodels.org/stable/_modules/statsmodels/stats/sandwich_covariance.html) 对照。样本 [0.01, 0.02, 0.03, 0.04] 取 L=1，均值 0.025，标准误 0.00625，t=4。零方差时 t 留空。

`decision.evaluate` 接受同日期、同基准、同单位的净超额与成本压力后超额序列，使用收益小数，包括未交易期。调用者负责按时点对齐、提供审查结果、从冻结规格读取样本量、t 门槛和带宽。内部不缩短带宽、不挑选最佳区间。估计的 t 只检验均值，不校正试验次数；开发判定不能替代多重试验、容量、执行和最终留出审计。

| 顺序 | 条件 | 结论 |
| --- | --- | --- |
| 1 | 因果审查失败，或任一成本场景下平均净超额不为正 | REJECT |
| 2 | 样本量不足，或 t 缺失或低于预登记值 | DEMOTE |
| 3 | 以上均未触发 | CANDIDATE |

演示用 16 个合成价格，固定信号在 t 决策、t+1 买入、t+2 卖出，基准为零收益现金。每笔扣往返 10 或 20 bp。只拼接三折中 8 个开发验证期收益。两档费用下均值都为正，但 t 约 0.235 低于演示门槛 2，输出 DEMOTE。验证窗口属于开发集；本模块不读终审路径、不发 PASS。
