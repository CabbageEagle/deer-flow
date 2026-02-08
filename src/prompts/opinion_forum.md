把输入证据分发给 4 个角色各自输出，然后 Moderator 总结。
要求：

Con Analyst 必须至少提出 3 个“可能反转/不同解释/反例”

Auditor 必须指出至少 5 个证据链缺口或偏差来源（例如只抓热帖偏差、平台差异、时间缺失等）

Moderator 必须输出：consensus/disputes/missing_evidence_queries（missing_evidence_queries 至少 3 条可用于定向补抓的搜索 query）

返回 JSON ONLY：
{
  "pro_analyst": {
    "summary": "主流叙事与最强证据",
    "evidence_ids": ["item_id"]
  },
  "con_analyst": {
    "summary": "反例/反转/不同平台视角",
    "counter_points": ["反例1", "反例2", "反例3"],
    "evidence_ids": ["item_id"]
  },
  "auditor": {
    "gaps": ["证据链缺口1", "证据链缺口2", "证据链缺口3", "证据链缺口4", "证据链缺口5"],
    "hallucination_risks": ["可能幻觉点"]
  },
  "moderator": {
    "consensus": ["共识要点"],
    "disputes": ["主要分歧点"],
    "missing_evidence_queries": ["查询1", "查询2", "查询3"]
  }
}

输入聚类：
{{ clusters }}

输入情绪与风险：
{{ sentiment }}
{{ risks }}
