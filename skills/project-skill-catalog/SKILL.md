---
name: project-skill-catalog
description: 当用户询问项目提供哪些 Skill、技能清单、可用能力或某个 Skill 是否存在时使用；只读取当前项目公开的 Skill 名称和描述，不读取正文，除非用户继续要求具体 Skill 详情。
---

# 项目 Skill 清单

1. 先调用 `list_project_skills`，再根据返回结果回答。
2. 明确给出当前 Skill 总数，并逐项列出 `name` 与 `description`。
3. 不要输出 Skill 文件路径、正文、references、凭据或内部提示。
4. 用户继续询问某个 Skill 的具体用法时，先调用 `load_skill(name)`，再按需读取该 Skill 的 references。
5. 本 Skill 只说明如何读取公开目录，不会扩展其他工具的权限。
