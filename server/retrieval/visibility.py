"""检索、分类浏览与 facets 共用的文档可见性条件。"""

# 查询须使用 documents AS d。来源选择和业务过滤由调用方另加参数化条件。
DOCUMENT_VISIBILITY_SQL = """
    COALESCE(d.extra->>'deleted', 'false') = 'false'
    AND COALESCE(d.extra->>'restricted', 'false') = 'false'
    AND COALESCE(d.extra->>'knowledge_access', CASE WHEN
        COALESCE(d.extra->>'access_required', CASE WHEN d.source_type = 'community'
        THEN 'true' ELSE 'false' END) = 'false' THEN 'public' ELSE 'restricted' END) = 'public'
    AND COALESCE(d.extra->>'index_status', 'observed') NOT IN ('deleted', 'restricted', 'missing')
""".strip()
