"""个人记账本核心包。

模块划分：
- models:      数据模型（Transaction、Budget）
- validators:  输入校验与金额/日期格式化
- db:          SQLite 连接与建表
- repository:  数据增删改查
- reports:     月度报表与预算执行统计
- io_utils:    CSV/JSON 导入导出
- ui:          控制台菜单界面
"""

__version__ = "1.0.0"
