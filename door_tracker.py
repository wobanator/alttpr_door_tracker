from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import QTimer, QEventLoop, QUrl, QPointF
from PyQt5.QtWebSockets import QWebSocket
import json
import sys
import signal
from enum import Enum
from layout import DungoenView, NODE_SIZE, GRID_SIZE

from tiles import TRANSITION

TIMER_TIMEOUT = 500

# SNES Speicheradressen
ADDR_GAME_MODULE = 0xF50010
ADDR_LINK_POS    = 0xF50020
ADDR_ROOM_ID     = 0xF500A0
ADDR_DUNGEON     = 0xF5040C

NOT_A_DUNGEON_VALUE = 0xFF

MAINMODULE_IN_DUNGEON        = 0x7
MAINMODULE_OUT_OF_GAME_TUPLE = (0x17, 0x0, 0x1, 0x1b)
MAINMODULE_IN_OVERWORLD      = 0x9

class SUBMODULE:
    DOOR_TRANSITION  = 0x02
    STAIRS           = 0x0E
    STAIRS_UP        = 0x12
    STAIRS_DOWN      = 0x13
    DROP_DOWN        = 0x07
    TELEPORT         = 0x15

SUPERTILE_SIZE   = 512
SUPERTILE_RASTER = GRID_SIZE

def to_int(data_slice):
    return int.from_bytes(data_slice, byteorder='little')


def make_pos(data, curr_room):
    x = to_int(data[2:4]) - SUPERTILE_SIZE * (curr_room & 0xf)
    y = to_int(data[0:2]) - SUPERTILE_SIZE * (curr_room >> 4)

    is_very_out_of_tile = lambda v: v < (-0.25 * SUPERTILE_SIZE) or v > (1.25 * SUPERTILE_SIZE)
    if is_very_out_of_tile(x) or is_very_out_of_tile(y):
        print("Read position far away from actual room:", x, y)
        return None

    normalize = lambda v: max(0, min(float(v)/SUPERTILE_SIZE, 1))

    return QPointF(normalize(x), normalize(y))

def get_transition_type(submodule):
    match submodule:
        case SUBMODULE.DOOR_TRANSITION:
            return TRANSITION.DOOR
        case SUBMODULE.STAIRS | SUBMODULE.STAIRS_UP | SUBMODULE.STAIRS_DOWN:
            return TRANSITION.STAIRS
        case SUBMODULE.DROP_DOWN:
            return TRANSITION.DROP_DOWN
        case SUBMODULE.TELEPORT:
            return TRANSITION.TELEPORT
        case _:
            return None

class LINK(Enum):
    IDLE         = 0x01
    IN_OVERWORLD = 0x02
    OUT_OF_GAME  = 0x03
    IN_DUNGEON   = 0x04

class LinkState:
    def __init__(self):
        self.state = LINK.IDLE
        
    def check_transition(self, mainmodule):
        new_state = None
        if   mainmodule == MAINMODULE_IN_DUNGEON:
            new_state = LINK.IN_DUNGEON
        elif mainmodule in MAINMODULE_OUT_OF_GAME_TUPLE:
            new_state = LINK.OUT_OF_GAME
        elif mainmodule == MAINMODULE_IN_OVERWORLD:
            new_state = LINK.IN_OVERWORLD

        # ignore starting tracker in dungeon to avoid wrong dungeon entry rooms
        if self.state == LINK.IDLE and new_state == LINK.IN_DUNGEON:
            return None

        if new_state and new_state != self.state:
            self.state = new_state
            return self.state
        else:
            return None


class WebSocket:
    def __init__(self, view):

        self.view = view

        self.websocket = QWebSocket()
        self.websocket.connected.connect(self.on_ws_connected)
        self.websocket.disconnected.connect(self.on_ws_disconnected)
        self.websocket.textMessageReceived.connect(self.on_ws_text_message)
        self.websocket.binaryMessageReceived.connect(self.on_ws_binary_message)

        self.timer = None

        self.eventloop = QEventLoop()

        self.connect_socket()

        self.dungeonGraph = None

        self.link_state = LinkState()
        self.transition_pos = None
        self.transition_type = None
        self.last_pos = None
        self.last_room = None

    def stopTimer(self):
        if self.timer:
            self.timer.stop()

    def startTimer(self, func):
        self.stopTimer()

        self.timer = QTimer()
        self.timer.timeout.connect(func)
        self.timer.start(TIMER_TIMEOUT)

    def on_ws_connected(self):
        print("🟢 WebSocket Connected!")
        self.connect_device()

    def on_ws_disconnected(self):
        print("🔴 WebSocket Disconnected!")
        self.startTimer(self.connect_socket)

    def connect_socket(self):
        uri = "ws://localhost:8080"
        print("Connecting to WebSocket...")
        self.websocket.open(QUrl(uri))


    def connect_device(self):
        # Start the periodic poll_timer once the connection is established
        devices = self.read_data({ "Opcode" : "DeviceList", "Space" : "SNES" }).get("Results", [])
        if not devices or len(devices) < 1:
            print("no device found. Please start emulator")
            self.startTimer(self.connect_device)
            return

        target_device = devices[0]
        print(f"connect to device: {target_device}")

        self.write_data({ "Opcode": "Attach", "Space": "SNES", "Operands": [target_device]})
        self.startTimer(self.poll_data)

    def poll_data(self):
        data = self.read_reg(ADDR_GAME_MODULE, 2)
        mainmodule = to_int(data[0])
        submodule = to_int(data[1])

        link_state_transition = self.link_state.check_transition(mainmodule)
        if link_state_transition != None:
            print("new link state:", link_state_transition)

        if link_state_transition != None and link_state_transition != LINK.IN_DUNGEON:
            print("clear current dungeon tab")
            self.dungeon = None

        # clear data e.g. on mirroring
        if mainmodule != MAINMODULE_IN_DUNGEON or self.link_state.state != LINK.IN_DUNGEON:
            # not in dungeon
            self.transition_pos = None
            self.transition_type = None
            self.last_pos = None
            self.last_room = None
            return

        data = self.read_reg(ADDR_ROOM_ID, 6)
        curr_room  = to_int(data[0:2])
        prev_room  = to_int(data[2:4])
        curr_floor = to_int(data[4:6])

        data = self.read_reg(ADDR_LINK_POS, 4)
        pos = make_pos(data, curr_room)

        data = self.read_reg(ADDR_DUNGEON, 2)
        curr_dungeon = to_int(data[0:2])

        if curr_dungeon == NOT_A_DUNGEON_VALUE:
            return

        if link_state_transition == LINK.IN_DUNGEON:
            self.dungeon = self.view.enterDungeon(curr_dungeon, curr_room)
            print(f"[!] Entered dungeon {hex(curr_dungeon)} in room {hex(curr_room)}:")
            
        if pos:
            self.dungeon.draw_link(curr_room, pos)

        # print("mainmodule", mainmodule, "submodule", hex(submodule), "pos", pos, "curr", hex(curr_room), "prev_room", hex(prev_room), "curr_floor", curr_floor, "curr_dungeon", curr_dungeon)

        undetected_transition = False
        transition_type = get_transition_type(submodule)
        if transition_type != None:
            if not self.transition_pos and self.last_pos:
                self.transition_pos = self.last_pos
                self.transition_type = transition_type
                print(f"[!] transition started: {hex(curr_room)}", self.transition_pos, self.transition_type)
        elif self.transition_pos and pos:
            print(f"[!] transition finished: {hex(prev_room)} {self.transition_pos} <-> {hex(curr_room)} {pos}")
            self.dungeon.dungeonGraph.transition(prev_room, self.transition_pos, curr_room, pos, self.transition_type)
            self.transition_pos = None
            self.transition_type = None
        elif self.last_room and self.last_room != curr_room:
            undetected_transition = True
            print(f"[!] magically entered a new room: {hex(self.last_room)} <-> {hex(curr_room)}")
    

        if not undetected_transition and pos:
            self.last_pos = pos
            self.last_room = curr_room

    def write_data(self, request):
        message = json.dumps(request)
        self.websocket.sendTextMessage(message)

    def read_data(self, request):
        self.write_data(request)
        self.eventloop.exec()
        received_message = self.received_message
        self.received_message = None
        return received_message

    def on_ws_text_message(self, message):
        self.received_message = json.loads(message)
        self.eventloop.quit()

    def on_ws_binary_message(self, message):
        self.received_message = message
        self.eventloop.quit()
        

    def read_reg(self, address, size):
        return self.read_data({
            "Opcode": "GetAddress",
            "Space": "SNES",
            "Operands": [hex(address), str(size)]
        })

if __name__ == "__main__":
    app = QApplication(sys.argv)
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    view = DungoenView()
    view.setWindowTitle("Door Rando Map Tracker")
    view.resize(1000, 1000)
    view.show()

    websocket = WebSocket(view)
    app.exec()
