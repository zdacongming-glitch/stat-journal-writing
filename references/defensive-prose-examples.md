# AC–AF：跨段防御与必要边界

原创虚构示例，仅为编辑判断；不代表真实研究结果。局部示例见[原示例索引](worked-examples.md)，执行办法见[防御性表达协议](defensive-prose.md)。只读与当前问题相关的一组。

## AC. 删除跨段重复，先写准主句

给定事实：正文已定义带固定截点的规则及其平方误差风险，定理只给该规则的上界；没有最优性结论。两段均在同一小节。

问题写法：

> Theorem 4 bounds the risk of the fixed-cutoff rule. It does not establish a minimax value.
>
> Figure 2 illustrates the risk bound as the cutoff varies. These curves do not certify minimax optimality.

修订：

> Theorem 4 bounds the risk of the fixed-cutoff rule.
>
> Figure 2 illustrates this upper bound as the cutoff varies.

第一句和“上界”已经界定对象。若原句写成“the optimal risk”，先改正主张再删尾句。删除后不补一句没有新信息的意义评价。

应保持：独立图注“The upper bound for the fixed-cutoff rule”可重复对象，帮助单独阅读图；另一节真的比较最优风险时也须明确两种量。不能只按“重复两次”删除。

## AD. 技术性否定、反例与披露各有作用

给定事实：证明只需二阶矩；关键工具避开额外的四阶矩假设；另有反例说明均匀结论在给定类上失败。

问题写法：

> The argument requires no fourth moment. This does not claim to dispense with every assumption, and no claim is made about all distributions.

修订：

> The argument requires only the stated second-moment condition.

此处原有“requires no fourth moment”本身也可保留；若与最近邻方法比较有依据且有作用，保留该优势表达及引用。无需将其升级为“最弱假设”。

应保持：已有完整参数类定义时，准确的反例句“Uniform consistency fails on this class”承载结果。期刊要求的真实 AI 使用声明也保留。两者都不能因否定或流程词而自动删除。

## AE. 前移必要边界，避免暗中扩大主张

给定事实：定理给出事先给定平滑度指数的调参规则；仅分析对响应线性的估计器。实验报告有限的六个设计点，未建立连续参数空间上的极限曲线。

问题写法：

> The tuning rule attains the bound. It is not adaptive to unknown smoothness.
>
> The curves give the limiting error. They are not values over a continuous asymptotic regime.

修订：

> With the smoothness index supplied, the tuning rule attains the stated bound for response-linear estimators.
>
> The curves connect error estimates at the six tested design points.

应保持：上述修订已经准确时不再补“未知指数未覆盖”“不是一般最优性”。原稿若靠尾句唯一地表达必要边界，不能只删尾句；若缺少调参方式或实验设计依据，向作者核实，不自行填入。

## AF. 移走内部自辩，不隐藏证据状态

给定事实：代数算例通过将明确常数代入假设验证可用性，没有随机实验；作者使用语言工具改写叙述且须披露，没有采用形式化证明系统。

问题写法：

> Substitution of these constants verifies the assumptions. This example is not a simulation and has not undergone external peer review or machine verification.

修订：

> Substitution of these constants verifies the assumptions.

代数验证的方式已清楚，普通审稿进度没有论证作用。语言工具使用声明保留在合适的披露位置，不移植到每个算例后。

应保持：若论文研究形式化证明，实际被机器检查的范围就是科学内容；若“verified”在当前语境会误导为形式验证，应改成准确的验证方式，不能只删其限制。作者明确要求保留或期刊要求的声明按实际要求处理。
