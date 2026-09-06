import sys
import random
import pydot
import json

from PyQt5.QtWidgets import QApplication, QGraphicsView, QGraphicsScene, QTabWidget, QMessageBox
from PyQt5.QtCore import QVariantAnimation, QEasingCurve, Qt, QPointF, QSize, QRectF, QPoint
from PyQt5.QtGui import QPainter, QPen, QBrush, QColor, QPainterPath, QImageReader, QPixmap

import tiles

NODE_SIZE = 256

GRID_SIZE = 4

def create_pixmap(nodeName):
    path = f"tiles/{nodeName}.png"
    reader = QImageReader(path)
    
    if not reader.canRead():
        print("Cannot read image: ", path)
        return QPixmap()

    reader.setScaledSize(QSize(NODE_SIZE, NODE_SIZE))
    return QPixmap.fromImage(reader.read())

def parse_edge(path_str):
    # Format: "e,x,y s,x,y x1,y1 x2,y2 x3,y3 ..."
    parts = path_str.split()
    points = []
    end_point = None

    handle_y = lambda y: NODE_SIZE - float(y)

    for p in parts:
        if p.startswith('e,'):
            coords = p[2:].split(',')
            end_point = QPointF(float(coords[0]), handle_y(coords[1]))
        elif p.startswith('s,'):
            print("starting points are not supports")
            continue 
        else:
            coords = p.split(',')
            points.append(QPointF(float(coords[0]), handle_y(coords[1])))

    if not points:
        return

    # QPainterPath für Bezier-Kurven erstellen
    path = QPainterPath()
    path.moveTo(points[0])

    # Graphviz speichert Pfade als kubische B-Splines (immer 3 Kontrollpunkte pro Segment)
    i = 1
    while i + 2 < len(points):
        path.cubicTo(points[i], points[i+1], points[i+2])
        i += 3

    # Wenn es einen Pfeilspitzen-Punkt (e) gibt, verbinden wir das Ende damit
    if end_point:
        path.lineTo(end_point)

    return (points[0], end_point, path)

def nodeName(room):
    return f"0x{room:02x}"

class DungeonGraph:
    def __init__(self, view):
        self.view = view
        self.graph = pydot.Dot(graph_type='digraph', splines='spline')
        self.graph.set_node_defaults(shape='none', margin=0)

        self.sinkSubGraph = pydot.Subgraph(rank='sink')
        self.graph.add_subgraph(self.sinkSubGraph)

        self.sameRank = {}

        self.tiles = tiles.Tiles("tiles.json")

    def draw(self):
        self.graph.write_raw("debug_dungeon.dot")
        json_output = self.graph.create(format='json').decode('utf-8')
        data = json.loads(json_output)

        nodes = {}
        edges = []

        for obj in data.get('objects', []):
            name = obj.get('name')
            if name.startswith('%'): continue

            pos = obj.get('pos', '0,0').split(',')
            nodes[name] = QRectF(float(pos[0]) - NODE_SIZE/2,
                                 NODE_SIZE - float(pos[1]) - NODE_SIZE/2,
                                 NODE_SIZE, NODE_SIZE)

        for edge in data.get('edges', []):
            edges.append({
                "from": data['objects'][edge['tail']]['name'],
                "to": data['objects'][edge['head']]['name'],
                "path_data": parse_edge(edge['pos']),
                "label": edge['label'],
                "headport": edge['headport'],
                "tailport": edge['tailport'],
            })

        self.view.draw_graph(nodes, edges)

    def enterDungeon(self, room):
        if not self.getNode(room):
            print("create dungeon entry node:", nodeName(room))
            self.sinkSubGraph.add_node(self.newNode(room))
            self.sameRank[nodeName(room)] = self.sinkSubGraph
            self.draw()

    def transition(self, src, src_pos, dst, dst_pos, transition_type):
        if not self.getEdge(src, src_pos, dst, dst_pos, transition_type) and not self.getEdge(dst, dst_pos, src, src_pos, transition_type):
            src_n = self.ensureNode(src)
            dst_n = self.ensureNode(dst)

            assert src_n != None

            e = pydot.Edge(nodeName(src), nodeName(dst), label=str(transition_type))
            tailport = self.tiles.get_port(nodeName(src), src_pos, transition_type)
            headport = self.tiles.get_port(nodeName(dst), dst_pos, transition_type)
            e.set('tailport', tailport)
            e.set('headport', headport)
            print("add new transition:", nodeName(src), src_pos, tailport, nodeName(dst), dst_pos, headport)
            self.graph.add_edge(e)

            self.check_for_same_rank(src_n, dst_n, tailport)

            self.draw()
        else:
            print("transition already exists:", nodeName(src), src_pos, nodeName(dst), dst_pos, transition_type)

    def getEdge(self, src, src_pos, dst, dst_pos, transition_type):
        return next((e for e in self.graph.get_edge(nodeName(src), nodeName(dst)) if \
            e.get('tailport') == self.tiles.get_port(nodeName(src), src_pos, transition_type) or \
            e.get('headport') == self.tiles.get_port(nodeName(dst), dst_pos, transition_type)), None)

    def ensureNode(self, room):
        n = self.getNode(room)
        if not n:
            n = self.newNode(room)
        return n

    def newNode(self, room):
        n = pydot.Node(nodeName(room), label=self.tiles.get_label(nodeName(room), NODE_SIZE))
        self.graph.add_node(n)
        return n

    def getNode(self, room):
        nodes = self.graph.get_node(nodeName(room))
        return nodes[0] if len(nodes) > 0 else None

    def check_for_same_rank(self, src, dst, src_port):
        # do same rank only for side transitions
        if self.tiles.is_side_transition(src.get_name(), src_port):
            dst_sub = self.sameRank.get(dst.get_name(), None)
            # do not add multple rank contrains to node
            if not dst_sub:
                src_sub = self.sameRank.get(src.get_name(), None)
                if not src_sub:
                    src_sub = pydot.Subgraph(rank='same')
                    src_sub.add_node(src)
                    self.sameRank[src.get_name()] = src_sub
                    self.graph.add_subgraph(src_sub)

                self.sameRank[dst.get_name()] = src_sub
                src_sub.add_node(dst)

    def delEdge(self, data):
        edges = self.graph.get_edge(data['from'], data['to'])
        for i in range(len(edges)):
            e = edges[i]
            if e.get('headport') == data['headport'] and e.get('tailport') == data['tailport']:
                idx = i
                break
        success = self.graph.del_edge(data['from'], dst=data['to'], index=idx)
        print(f"delete edge {data}: {success}")
        self.draw()
        

class DungoenTab(QGraphicsView):
    def __init__(self, dungeon_idx):
        super().__init__()
        self.scene = QGraphicsScene()
        self.setScene(self.scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QBrush(QColor("#2b2b2b"))) # Dark theme

        self.dungeonGraph = DungeonGraph(self)

        self.tileMap = {}
        self.linkItem = None

        self.edgeItems = {}

        self.dungeon_idx = dungeon_idx
        self.item_animation = None

        self.saved_cursor = None
        self.viewport().setMouseTracking(True)
        self.setDragMode(QGraphicsView.ScrollHandDrag)

        self.port_colors = {
            str(tiles.TRANSITION.DOOR):      QColor("#e6194b"),
            str(tiles.TRANSITION.STAIRS):    QColor("#3cb44b"),
            str(tiles.TRANSITION.DROP_DOWN): QColor("#ffe119"),
            str(tiles.TRANSITION.TELEPORT):  QColor("#4363d8"),
        }
        self.edge_colors = [
            QPen(QColor("#a0f58231"), 3),
            QPen(QColor("#a0911eb4"), 3),
            QPen(QColor("#a042d4f4"), 3),
            QPen(QColor("#a0f032e6"), 3),
            QPen(QColor("#a0bfef45"), 3),
            QPen(QColor("#a0fabed4"), 3),
            QPen(QColor("#a0469990"), 3),
            QPen(QColor("#a0dcbeff"), 3),
            QPen(QColor("#a09A6324"), 3),
            QPen(QColor("#a0fffac8"), 3),
            QPen(QColor("#a0800000"), 3),
            QPen(QColor("#a0aaffc3"), 3),
            QPen(QColor("#a0808000"), 3),
            QPen(QColor("#a0ffd8b1"), 3),
            QPen(QColor("#a0000075"), 3),
        ]


    def draw_graph(self, nodes, edges):
        self.scene.clear()
        self.tileMap = {}
        self.edgeItems = {}
        self.linkItem = None

        # --- DRAW NODES & PORTS ---
        for name, node in nodes.items():

            # Draw Node Body
            item = self.scene.addPixmap(create_pixmap(name))
            item.setPos(node.topLeft())
            item.setZValue(1)

            self.tileMap[name] = item

        edge_cnt = 0
        for e in edges:
            p_start, p_end, path = e['path_data']
            port_color = self.port_colors[e['label']]

            # Draw Edge
            self.scene.addPath(path, self.edge_colors[edge_cnt]).setZValue(2)

            # Draw Port Indicators (little circles)
            start_item = self.scene.addEllipse(p_start.x()-4, p_start.y()-4, 8, 8, QPen(Qt.GlobalColor.black), QBrush(port_color))
            end_item   = self.scene.addEllipse(p_end.x()-4, p_end.y()-4, 8, 8, QPen(Qt.GlobalColor.black), QBrush(port_color))

            start_item.setZValue(3)
            end_item.setZValue(3)

            self.edgeItems[start_item] = e
            self.edgeItems[end_item] = e

            edge_cnt += 1
            if edge_cnt >= len(self.edge_colors):
                edge_cnt = 0

        # Adjust camera bounds
        self.setSceneRect(self.scene.itemsBoundingRect().adjusted(-50, -50, 50, 50))

    def draw_link(self, room, pos):
        LINK_SIZE = 10
        roomItem = self.tileMap.get(nodeName(room))
        if roomItem:
            if not self.linkItem:
                self.linkItem = self.scene.addEllipse(0, 0, LINK_SIZE, LINK_SIZE, QPen(Qt.GlobalColor.black), QBrush(QColor("#ff22de")))
                self.linkItem.setZValue(4)

            self.linkItem.setPos(roomItem.mapToScene(pos*NODE_SIZE))
            self.ensure_item_visible_animated(roomItem)


    def ensure_item_visible_animated(self, item, margin=20, duration=500):
        """
        Scrolls the minimal distance required to make the item fully visible.
        If the item is already completely visible, no scrolling happens.
        """
        if not item:
            return

        # 1. Get the item's bounds in scene coordinates, padded with a small safety margin
        item_rect = item.sceneBoundingRect().adjusted(-margin, -margin, margin, margin)

        # 2. Get the current viewport rectangle in scene coordinates
        viewport_rect = self.mapToScene(self.viewport().rect()).boundingRect()

        # If the item is already entirely within the viewport, do nothing!
        if viewport_rect.contains(item_rect):
            return

        # 3. Calculate the minimal adjustments needed for X and Y axes
        current_center = viewport_rect.center()
        target_center_x = current_center.x()
        target_center_y = current_center.y()

        # Horizontal correction
        if item_rect.width() < viewport_rect.width():
            if item_rect.left() < viewport_rect.left():
                target_center_x += (item_rect.left() - viewport_rect.left())
            elif item_rect.right() > viewport_rect.right():
                target_center_x += (item_rect.right() - viewport_rect.right())
        else:
            # If the item is wider than the viewport, fallback to centering its X axis
            target_center_x = item_rect.center().x()

        # Vertical correction
        if item_rect.height() < viewport_rect.height():
            if item_rect.top() < viewport_rect.top():
                target_center_y += (item_rect.top() - viewport_rect.top())
            elif item_rect.bottom() > viewport_rect.bottom():
                target_center_y += (item_rect.bottom() - viewport_rect.bottom())
        else:
            # If the item is taller than the viewport, fallback to centering its Y axis
            target_center_y = item_rect.center().y()

        target_center = QPointF(target_center_x, target_center_y)

        # 4. Animate from the current viewport center to the calculated minimal target center
        if self.item_animation and self.item_animation.state() == QVariantAnimation.Running:
            self.item_animation.stop()

        self.item_animation = QVariantAnimation(self)
        self.item_animation.setDuration(duration)
        self.item_animation.setStartValue(current_center)
        self.item_animation.setEndValue(target_center)
        self.item_animation.setEasingCurve(QEasingCurve.OutCubic)
        
        self.item_animation.valueChanged.connect(self.centerOn)
        self.item_animation.start()

    def edgeItemUnderMouse(self, event):
        scenePos = self.mapToScene(event.pos())
        item = self.scene.itemAt(scenePos, self.transform())

        return item if item and item in self.edgeItems else None

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.NoButton and self.edgeItemUnderMouse(event):
            if not self.saved_cursor:
                self.saved_cursor = self.viewport().cursor().shape()
                self.viewport().setCursor(Qt.PointingHandCursor)
        elif self.saved_cursor:
            self.viewport().setCursor(self.saved_cursor)
            self.saved_cursor = None
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):

        item = self.edgeItemUnderMouse(event)
        if item:
            event.accept()
            data = self.edgeItems[item]
            reply = QMessageBox.question(self,
                'Do you want to delete this edge?',
                json.dumps({k: data[k] for k in ['from', 'to', 'label', 'headport', 'tailport']}, indent=4),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if reply == QMessageBox.Yes:
                self.dungeonGraph.delEdge(data)

        else:
            super().mouseDoubleClickEvent(event)


class DungoenView(QTabWidget):
    def __init__(self):
        super().__init__()

    def enterDungeon(self, dungeon_idx, room):
        dungeon_tab = None
        for i in range(self.count()):
            w = self.widget(i)
            if w.dungeon_idx == dungeon_idx:
                self.setCurrentIndex(i)
                dungeon_tab = w
                break
        
        if not dungeon_tab:
            dungeon_names = {
                0x00: "Sewer Passage",
                0x02: "Hyrule Castle",
                0x04: "Eastern Palace",
                0x06: "Desert Palace",
                0x08: "Castle Tower",
                0x0A: "Swamp Palace",
                0x0C: "Dark Palace",
                0x0E: "Misery Mire",
                0x10: "Skull Woods",
                0x12: "Ice Palace",
                0x14: "Tower of Hera",
                0x16: "Gargoyle's Domain",
                0x18: "Turtle Rock",
                0x1A: "Ganon's Tower",
            }
            dungeon_tab = DungoenTab(dungeon_idx)
            self.addTab(dungeon_tab, dungeon_names.get(dungeon_idx, hex(dungeon_idx)))
            self.setCurrentIndex(self.count()-1)

        dungeon_tab.dungeonGraph.enterDungeon(room)
        return dungeon_tab

def example_graph(view):

    POS_NNE = QPointF(0.75, 0)
    POS_N   = QPointF(0.5,  0)
    POS_NNW = QPointF(0.25, 0)
    POS_NWW = QPointF(0,  0.25)
    POS_W   = QPointF(0,  0.5)
    POS_SWW = QPointF(0,  0.75)
    POS_SSW = QPointF(0.25, 1)
    POS_S   = QPointF(0.5,  1)
    POS_SSE = QPointF(0.75, 1)
    POS_NEE = QPointF(1, 0.25)
    POS_E   = QPointF(1, 0.5)
    POS_SEE = QPointF(1, 0.75)

    view.dungeonGraph.enterDungeon(0x61)
    view.dungeonGraph.transition(0x61, POS_N, 0x51, POS_S, tiles.TRANSITION.STAIRS)
    view.dungeonGraph.transition(0x51, POS_S, 0x61, POS_N, tiles.TRANSITION.STAIRS)
    view.dungeonGraph.transition(0x61, POS_E, 0x51, POS_N, tiles.TRANSITION.DOOR)
    view.dungeonGraph.transition(0x61, POS_NWW, 0xa1, POS_E, tiles.TRANSITION.DOOR)
    view.dungeonGraph.transition(0x61, POS_W, 0x60, POS_E, tiles.TRANSITION.DOOR)
    view.dungeonGraph.transition(0x60, POS_NEE, 0x62, POS_W, tiles.TRANSITION.DOOR)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    view = DungoenTab(0)
    example_graph(view)
    view.setWindowTitle("Pydot + PyQt: Custom Port Routing")
    view.resize(1000, 1000)
    view.show()
    sys.exit(app.exec())
