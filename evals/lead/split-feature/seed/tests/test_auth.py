import unittest

from app.auth import Auth, User, hash_password

SALT = b"salt"


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.auth = Auth({"ann": User("ann", SALT, hash_password("right", SALT))})

    def test_right_password(self):
        self.assertTrue(self.auth.login("ann", "right"))

    def test_wrong_password_and_unknown_user(self):
        self.assertFalse(self.auth.login("ann", "wrong"))
        self.assertFalse(self.auth.login("bob", "right"))


if __name__ == "__main__":
    unittest.main()
