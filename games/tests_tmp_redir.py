from games.tests_board_live import LiveBase
class T(LiveBase):
    def test_x(self):
        self.client.force_login(self.white)
        r = self.client.get('/games/board/history/')
        print('REDIRECT', r.status_code, r.get('Location'))
