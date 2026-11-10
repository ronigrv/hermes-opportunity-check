from . import tools

def register(ctx):
    for name, handler, schema in (
        ('find_agent_work', tools.find_agent_work, tools.FIND_SCHEMA),
        ('check_github_task', tools.check_github_task, tools.CHECK_SCHEMA),
        ('screen_github_tasks', tools.screen_github_tasks, tools.SCREEN_SCHEMA),
        ('screen_agent_work', tools.screen_agent_work, tools.SCREEN_WORK_SCHEMA),
    ):
        ctx.register_tool(name=name, toolset='opportunity_check', schema=schema, handler=handler)
    ctx.register_tool(name='watch_agent_work', toolset='opportunity_check', schema=tools.WATCH_SCHEMA,
                      handler=lambda args, **kwargs: tools.watch_agent_work(args, ctx.state))
