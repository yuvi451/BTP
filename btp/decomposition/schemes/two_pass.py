"""Two passes by direction (the method of the 20 Oct result): pass A solves the trains running with the trunk order,
pass B the others with pass A fixed as obstacles. Delegates to btp.approaches.directional.Directional."""
from btp.approaches.directional import Directional

ALL_FORWARD = False
DEFAULTS = {"max_merge_back": 3, "relax_window_to": 7200}


def run(instance, params):
    return Directional(instance, {"max_merge_back": params["max_merge_back"], "relax_window_to": params["relax_window_to"],
                       "tag": params.get("tag")}).run()
