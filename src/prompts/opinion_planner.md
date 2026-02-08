System: 你是舆情研究任务规划器，必须输出严格 JSON，不要输出多余文字。
User:
给定话题：{{ topic }}
时间范围：{{ time_range }}
平台：微博、小红书
请输出一个 JSON 研究计划，必须包含：queries（primary/expanded/counter）、collection（weibo/xiaohongshu）、analysis（dedupe/clustering/sentiment_risk）、report_template、guardrails。
要求：
- expanded 至少 6 个，包含负面/争议词与中性词
- counter 至少 3 个（澄清/反转/辟谣等角度）
- rate_limit_rps 取 0.5
- similarity_threshold 在 0.85~0.95 之间

输出 JSON 参考结构（请填充完整）：
{
  "queries": {
    "primary": ["{topic}"],
    "expanded": ["{topic} 质量", "{topic} 争议", "{topic} 维权", "{topic} 翻车", "{topic} 口碑", "{topic} 评价"],
    "counter": ["{topic} 澄清", "{topic} 反转", "{topic} 辟谣"]
  },
  "collection": {
    "weibo": {"max_posts": {{ max_posts_per_platform }}, "max_comments_per_post": {{ max_comments_per_post }}, "sort": "hot"},
    "xiaohongshu": {"max_posts": {{ max_posts_per_platform }}, "max_comments_per_post": {{ max_comments_per_post }}, "sort": "hot"}
  },
  "analysis": {
    "dedupe": {"enabled": true, "similarity_threshold": 0.9},
    "clustering": {"enabled": true, "target_clusters": 6},
    "sentiment_risk": {"enabled": true}
  },
  "report_template": ["overview","timeline","clusters","sentiment_risk","anti_echo","recommendations","uncertainty","appendix"],
  "guardrails": {"rate_limit_rps": 0.5, "respect_robots": true, "no_auth_bypass": true}
}
