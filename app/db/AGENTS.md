# 数据库模块约束

- PostgreSQL 结构变更必须新增递增的 `app/db/migrations/postgresql/Vxxx__*.sql` 文件。
- 新迁移应可安全重复执行；能使用 `IF NOT EXISTS` 时使用，不能使用时通过版本登记或显式条件保证幂等。已执行的迁移文件不得修改，项目启动会自动执行未登记版本。
- 迁移 SQL 只维护 PostgreSQL。
- 数据库诊断不得输出连接凭据；异常映射遵循顶层异常基线。
