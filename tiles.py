import json
import re
from enum import Enum

from PyQt5.QtCore import QPointF

class TRANSITION(Enum):
    DOOR = "DOOR"
    STAIRS = "STAIRS"
    DROP_DOWN = "DROP_DOWN"
    TELEPORT = "TELEPORT"

def create_pos(json_pos):
    return QPointF(json_pos['x'], json_pos['y'])

def create_transition(json_data, port_pattern):
    port = json_data['port']
    if not re.fullmatch(port_pattern, port):
        raise Exception(f"port pattern does not match to '{port_pattern}': " + json.dumps(json_data))
    return {
        'port': port,
        'pos': create_pos(json_data['pos'])
    }

def get_port(transitions, pos):
    if len(transitions) == 0:
        return 't:c'
    else:
        for t in transitions:
            print(t, (o:=t['pos'], dx:=pos.x()-o.x(), dy:=pos.y()-o.y(), dx*dx + dy*dy)[-1])
        
        # dotProduct seems to do other things
        # t = max(transitions, key=lambda t: QPointF.dotProduct(t['pos'], pos))
        t = min(transitions, key=lambda t: (o:=t['pos'], dx:=pos.x()-o.x(), dy:=pos.y()-o.y(), dx*dx + dy*dy)[-1])
        return t['port']

def create_grid_label(node_size, grid_size):
    rows = []
    for r in range(grid_size):
        width  = node_size / grid_size
        height = node_size / grid_size
        tds = []
        for c in range(grid_size):
            tds.append(f'<TD PORT="{c}_{r}" WIDTH="{width}" HEIGHT="{height}" FIXEDSIZE="TRUE"></TD>')
        rows.append(f"<TR>{''.join(tds)}</TR>")

    if len(rows) == 0:
        rows = ["<TR><TD></TD></TR>"]

    return f'<<TABLE PORT="t" CELLSPACING="0" FIXEDSIZE="TRUE" WIDTH="{node_size}" HEIGHT="{node_size}">{"".join(rows)}</TABLE>>'

class Tile:
    def __init__(self, json_data):
        default_pattern = '([nswec]|[ns][we])'
        match json_data['portType']:
            case 'grid_2x2':
                port_pattern = '[0-1]_[0-1]:' + default_pattern
            case 'grid_4x4':
                port_pattern = '[0-3]_[0-3]:' + default_pattern
            case 'default':
                port_pattern = default_pattern
            case _:
                raise Exception("unknown port type: " + json.dumps(json_data))

        self.portType = json_data['portType']
        self.doors = []
        self.stairs = []

        for door in json_data['doors']:
            self.doors.append(create_transition(door, port_pattern))

        for stairs in json_data['stairs']:
            self.stairs.append(create_transition(stairs, port_pattern))

    def get_door(self, pos):
        return get_port(self.doors, pos)

    def get_stairs(self, pos):
        return get_port(self.stairs, pos)

    def get_label(self, node_size):
        match self.portType:
            case 'grid_2x2':
                return create_grid_label(node_size, 2)
            case 'grid_4x4':
                return create_grid_label(node_size, 4)
            case 'default':
                return create_grid_label(node_size, 0)

    def is_side_transition(self, port):
        match self.portType:
            case 'grid_2x2':
                pattern = r"0_(0:s?w|1:n?w)|1_(0:s?e|1:n?e)"
            case 'grid_4x4':
                pattern = r"0_(0:s?w|[1-2]:[ns]?w|3:n?w)|3_(0:s?e|[1-2]:[ns]?e|3:n?e)"
            case 'default':
                pattern = r"[we]"
        
        return re.fullmatch(pattern, port)


class Tiles:
    def __init__(self, TILES_FILE):

        with open(TILES_FILE, 'r') as f:
            data = json.load(f)

        self.tiles = {}
        for tile_name, tile_data in data.items():
            self.tiles[tile_name] = Tile(tile_data)

    def get_port(self, name, pos, transition_type):
        tile = self.tiles.get(name, None)
        if tile == None:
            return 't:c'
        
        match transition_type:
            case TRANSITION.DOOR:
                return tile.get_door(pos)
            case TRANSITION.STAIRS:
                return tile.get_stairs(pos)
            case _:
                return 't:c'

    def get_label(self, name, node_size):
        tile = self.tiles.get(name, None)
        if tile == None:
            return create_transition(node_size, 0)
        else:
            return tile.get_label(node_size)

    def is_side_transition(self, name, port):
        tile = self.tiles.get(name, None)
        if tile == None:
            return False
        else:
            return tile.is_side_transition(port)
        

import sys
from PyQt5.QtCore import Qt, QSize, QRectF, QLineF
from PyQt5.QtWidgets import QApplication, QGraphicsView, QGraphicsScene
from PyQt5.QtGui import QPen, QBrush, QColor, QPainterPath, QImageReader, QPixmap, QFont

NODE_SIZE = 256

def create_pixmap(nodeName):
    path = f"tiles/{nodeName}.png"
    reader = QImageReader(path)
    
    if not reader.canRead():
        print("Cannot read image: ", path)
        return QPixmap()

    reader.setScaledSize(QSize(NODE_SIZE, NODE_SIZE))
    return QPixmap.fromImage(reader.read())

def create_pos_rect(pos):
    RECT_SIZE=8

    return QRectF(
        pos.x()*NODE_SIZE - RECT_SIZE/2,
        pos.y()*NODE_SIZE - RECT_SIZE/2,
        RECT_SIZE, RECT_SIZE)

def get_port_pos(port, portType):

    match portType:
        case 'grid_2x2':
            grid_scale = 0.5
        case 'grid_4x4':
            grid_scale = 0.25
        case 'default':
            grid_scale = 1

    pos = QPointF(0.5*grid_scale, 0.5*grid_scale)

    m = re.match(r"((?P<grid>(?P<x>\d+)_(?P<y>\d+)):)?(?P<dir1>[ns])?(?P<dir2>[wec])?", port)
    assert m

    data = m.groupdict()

    if data['grid']:
        pos += QPointF(grid_scale*int(data['x']), grid_scale*int(data['y']))

    if data['dir1'] == 'n':
        pos += QPointF(0, -0.5*grid_scale)
    elif data['dir1'] == 's':
        pos += QPointF(0, 0.5*grid_scale)

    if data['dir2'] == 'w':
        pos += QPointF(-0.5*grid_scale, 0)
    elif data['dir2'] == 'e':
        pos += QPointF(0.5*grid_scale, 0)

    return pos * NODE_SIZE

def show_all_tiles(tiles):

    class HidingGraphicsScene(QGraphicsScene):
        def mousePressEvent(self, event):
            clicked_item = self.itemAt(event.scenePos(), self.views()[0].transform())
            if clicked_item:
                clicked_item.setVisible(False)

            super().mousePressEvent(event)

    app = QApplication(sys.argv)
    view = QGraphicsView(HidingGraphicsScene())

    scene = view.scene()
    x = 0
    y = 0
    for name, tile in tiles.tiles.items():
        item = scene.addPixmap(create_pixmap(name))
        item.setPos(x, y)
        
        nameItem = scene.addText(name, QFont("Arial", 18))
        nameItem.setPos(NODE_SIZE/2 - nameItem.boundingRect().width()/2, NODE_SIZE/2-nameItem.boundingRect().height()/2)
        nameItem.setParentItem(item)

        for door in tile.doors:
            door_rect = create_pos_rect(door['pos'])
            scene.addEllipse(door_rect, QPen(Qt.GlobalColor.black), QBrush(QColor("#f1c40f"))).setParentItem(item)
            scene.addLine(QLineF(door_rect.center(), get_port_pos(door['port'], tile.portType)), QPen(QColor("#91000f"), 3)).setParentItem(item)

        for stairs in tile.stairs:
            stairs_rect = create_pos_rect(stairs['pos'])
            scene.addEllipse(stairs_rect, QPen(Qt.GlobalColor.black), QBrush(QColor("#ff22de"))).setParentItem(item)
            scene.addLine(QLineF(stairs_rect.center(), get_port_pos(stairs['port'], tile.portType)), QPen(QColor("#9f00de"), 3)).setParentItem(item)

        x += NODE_SIZE + 20
        if x >= NODE_SIZE * 4:
            x = 0
            y += NODE_SIZE + 20

    view.setSceneRect(0, 0, (NODE_SIZE+20)*4, y + NODE_SIZE)
    view.resize((NODE_SIZE+20)*4, 1000)
    view.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    tiles = Tiles("tiles.json")

    show_all_tiles(tiles)
