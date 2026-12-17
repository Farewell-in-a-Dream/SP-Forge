# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile material-group branches into the slot sets used by outfit controls."""

from .board import GROUP, GROUP_OUT, MAT, SW
from .delivery import require


def input_links(node):
    return [link for socket in node.inputs for link in socket.links]


def read_groups(tree, scope):
    groups = {}
    parents = {}
    switches = {}
    group_wires = []

    def inputs(node):
        require(all(len(socket.links) <= 1 for socket in node.inputs), '每个输入插口只能接一条线 '+node.name)
        return input_links(node)

    for node in tree.nodes:
        if node.bl_idname == GROUP:
            require(node.get('scope'), '材质组未连接到网格 '+(node.caption.strip() or node.name))
        if node.get('scope') != scope:
            continue
        if node.bl_idname == GROUP:
            name = node.caption.strip()
            require(name, '请给材质组填写名称')
            members = inputs(node)
            require(members, '空材质组 '+name)
            output = list(node.outputs[0].links)
            require(len(output) == 1, '请将材质组连到唯一一个切换节点 '+name)
            group_wires.extend(members + output)
            groups[node] = [link.from_node for link in members]
            for source in groups[node]:
                require(source not in parents, '同一材质球或开关只能加入一个材质组 '+source.name)
                parents[source] = node
        elif node.bl_idname == SW:
            links = inputs(node)
            branches = [link.from_node for link in links if link.from_node.bl_idname == GROUP]
            if not branches:
                continue
            require(len(branches) == len(links), '总开关不能混接材质组和材质球 '+node.name)
            require(len(branches) >= 2, '总开关至少接两个材质组 '+node.name)
            require(len(set(branches)) == len(branches), '总开关重复连接同一材质组 '+node.name)
            require(len({group.caption.strip().casefold() for group in branches}) == len(branches), '同一总开关下的材质组名称不能重复 '+node.name)
            require(not node.outputs[0].is_linked, '总开关无需连接原始材质实例 '+node.name)
            switches[node] = branches

    # Check topology before is_valid, since Blender can also mark cycle wires invalid.
    visited = set()
    active = set()

    def visit(switch):
        require(switch not in active, '材质组与总开关形成循环 '+switch.name)
        if switch in visited:
            return
        active.add(switch)
        for group in switches[switch]:
            for member in groups[group]:
                if member in switches:
                    visit(member)
        active.remove(switch)
        visited.add(switch)

    for switch in switches:
        visit(switch)
    for link in group_wires:
        require(link.is_valid and not link.is_muted and not link.from_node.mute and not link.to_node.mute,
                '材质组连线无效或已静音 '+link.from_node.name+' → '+link.to_node.name)
    return groups, switches, parents


def outfit_controls(groups, switches, parents, part_slots, switch_slots, shortcut):
    rows = []

    def visit(switch):
        choices = []
        row = dict(kind='outfit', key=shortcut(switch), label=switch.caption.strip() or '总开关', node=switch.name, choices=choices)
        rows.append(row)  # A parent must precede any nested control.
        occupied = set()
        for group in switches[switch]:
            slots = set()
            for member in groups[group]:
                if member in switches:
                    bound = visit(member)
                elif member.bl_idname == MAT:
                    bound = part_slots.get(member, ())
                else:
                    bound = switch_slots.get(member, ())
                require(bound, '材质组包含未连接或没有可导出三角面的部件 '+group.caption+' · '+(member.label or member.name))
                require(slots.isdisjoint(bound), '同一材质组重复包含网格分段 '+group.caption)
                slots.update(bound)
            require(occupied.isdisjoint(slots), '同一总开关的多个选项包含相同网格分段 '+(switch.caption or switch.name))
            occupied.update(slots)
            choices.append(dict(label=group.caption.strip(), slots=sorted(slots)))
        row['slots'] = sorted(occupied)
        return occupied

    occupied = set()
    for switch in switches:
        if switch in parents:
            continue
        slots = visit(switch)
        require(occupied.isdisjoint(slots), '网格分段重复加入多个互不嵌套的总开关 '+(switch.caption or switch.name))
        occupied.update(slots)
    return rows
