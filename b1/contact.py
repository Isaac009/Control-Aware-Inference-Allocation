"""Finger-to-target contact at the final MuJoCo substep of a control tick."""
TARGETS = ("milk_1_main", "wooden_cabinet_1_cabinet_middle", "plate_1_main", "wine_bottle_1_main")


def geometry(task, task_id):
    model = task.model
    hands = task.robot.gripper.important_geoms
    left, right = ([int(model.geom(name).id) for name in hands[key]]
                   for key in ("left_finger","right_finger"))
    target = [j for j in range(model.ngeom)
              if model.body(int(model.geom_bodyid[j])).name == TARGETS[task_id]
              and (model.geom_contype[j] or model.geom_conaffinity[j])]
    if not (target and left and right) or set(left) & set(right):
        raise ValueError("missing target or ambiguous finger geometry")
    return dict(left=left, right=right, target=target, body=TARGETS[task_id],
                names={str(j):model.geom(j).name for j in left+right+target})


def classify(geom, pairs):
    mask = 0
    for a,b in pairs:
        for finger,target in ((a,b),(b,a)):
            if target in geom["target"]:
                if finger in geom["left"]:
                    mask |= 1
                if finger in geom["right"]:
                    mask |= 2
    return mask


def measure(task, geom):
    data = task.data
    # Only active, non-separated contacts. Keep unrelated active finger contacts
    # as controls so the task label can be checked from geometry IDs.
    fingers = geom["left"]+geom["right"]
    contacts = data.contact
    pairs = []
    for j in range(data.ncon):
        contact = contacts[j]
        a,b = int(contact.geom1),int(contact.geom2)
        if (a in fingers or b in fingers) and contact.efc_address>=0 and contact.dist<=0:
            pairs.append([a,b])
    return dict(mask=classify(geom,pairs), pairs=pairs,
                fingers=task._last["robot0_gripper_qpos"].tolist())
