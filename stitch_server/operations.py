from stitch_server.db import set_setting


def save_settings(controller, values):
    with controller.db.connect(write=True) as conn:
        set_setting(conn, "values", {k: v for k, v in values.model_dump().items() if k not in controller.external})
        set_setting(conn, "configured", True)
    controller.last_scan = 0


def schedule(controller, config):
    pass


def maintenance(controller):
    pass


def install_routes(app, get_controller, auth):
    pass
