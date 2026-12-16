import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from planner import plan, resolve


def item(name, x, role="Button"):
    return {"role": role, "name": name, "x": x, "y": 45, "w": 20, "h": 18}


DEMO = [
    item("Синяя кнопка", 120), item("Зелёная кнопка", 65), item("Поле заметки", 110, "Edit"),
    item("Добавить", 140), item("Очистить", 170), item("Готово", 210),
]


def command(text, items=DEMO):
    return plan(text, items, (640, 480))


class PlannerTests(unittest.TestCase):
    def test_find(self):
        for phrase in ("Луч, где зелёная кнопка?", "покажи кнопку зеленую", "Обведи зелёную кнопку",
                       "выдели зеленую", "Покажи, где находится зелёная кнопка", "где кнопка зеленая"):
            with self.subTest(phrase=phrase):
                self.assertEqual(command(phrase), [{"op": "show", "x": 65, "y": 45, "label": "Зелёная кнопка"}])

    def test_actions(self):
        for text, op, label in [
            ("кликни по синей кнопке", "click", "Синяя кнопка"),
            ("нажми на кнопку Добавить", "click", "Добавить"),
            ("Нажми «Очистить»", "click", "Очистить"),
            ("Нажми два раза готово", "double", "Готово"),
            ("Двойной клик по полю заметки", "double", "Поле заметки"),
            ("Щёлкни по зелёной кнопке", "click", "Зелёная кнопка"),
        ]:
            with self.subTest(text=text):
                action, = command(text)
                self.assertEqual((action["op"], action["label"]), (op, label))

    def test_numbers(self):
        for phrase in ("покажи все кнопки", "покажи номера", "покажи номера кнопок", "номера"):
            self.assertEqual(command(phrase), [{"op": "numbers"}])
        for phrase in ("нажми номер 3", "нажми номер три", "Покажи под номером три", "Покажи №3", "обведи #3"):
            with self.subTest(phrase=phrase):
                self.assertEqual(command(phrase)[0]["label"], "Поле заметки")
        for phrase in ("номер 0", "номер ноль", "номер минус один", "номер 12", "номер три и два", "№15"):
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                command("нажми " + phrase)
        hundred = [item(str(i), i) for i in range(128)]
        for phrase in ("сто двадцать три", "123", "кнопка сто двадцать три"):
            self.assertEqual(resolve(phrase, hundred)["name"], "123")
        self.assertIs(resolve("номер сто двадцать три", hundred), hundred[122])
        self.assertIs(resolve("номер двадцать", hundred), hundred[19])
        self.assertIs(resolve("ноль", hundred), hundred[0])

    def test_text(self):
        for text in ("Привет, Ёжик! 🙂", "C:\\Users\\Тест", "«строка, затем нажми ввод»",
                     "Приду потом домой", "для Меня  123  ", "Пиши: Они придут завтра!", "СТОП"):
            self.assertEqual(command("напиши " + text), [{"op": "type", "text": text}])
        self.assertEqual(command("введи:  Код123")[-1]["text"], " Код123")
        for text in ("введи", "Напиши   ", "введи \nhello", "введи Ф\tА", "напиши " + "а" * 2001):
            with self.subTest(text=text), self.assertRaises(ValueError):
                command(text)

    def test_chain(self):
        steps = command("нажми поле заметки, затем напиши Привет, мир!, потом нажми Добавить")
        self.assertEqual([s["op"] for s in steps], ["click", "type", "click"])
        self.assertEqual(steps[1]["text"], "Привет, мир!")
        self.assertEqual(command("нажми синюю кнопку потом стоп"), [{"op": "stop"}])
        self.assertEqual(command("другая команда затем остановись"), [{"op": "stop"}])
        with self.assertRaises(ValueError):
            command("нажми синюю кнопку затем непонятный текст")
        with self.assertRaises(ValueError):
            command(" затем ".join(["нажми синюю кнопку"] * 9))

    def test_keyboard(self):
        for label, key in [("ввод", "enter"), ("клавишу таб", "tab"), ("пробел", "space"),
                           ("контрол а", "ctrl+a"), ("CTRL + F", "ctrl+f"), ("контроль плюс си", "ctrl+c"),
                           ("контрол зет", "ctrl+z"), ("стрелку влево", "left"), ("page down", "pagedown")]:
            with self.subTest(label=label):
                self.assertEqual(command("нажми " + label), [{"op": "key", "key": key}])
        self.assertEqual(command("нажми кнопку Ввод", [item("Ввод", 15)])[0]["op"], "click")

    def test_scroll(self):
        for phrase, steps in [("прокрути вниз", -3), ("прокрути вверх на два шага", 2),
                              ("пролистай страницу вниз на 10", -10), ("прокрути вниз два раза", -2)]:
            self.assertEqual(command(phrase), [{"op": "scroll", "amount": steps}])

    def test_say(self):
        self.assertIn("Поле заметки", command("Что на экране?")[0]["text"])
        self.assertNotIn("Поле заметки", command("Прочитай кнопки")[0]["text"])
        self.assertEqual(command("Прочитай номер три"), [{"op": "say", "text": "Поле заметки"}])
        self.assertEqual(command("прочитай кнопку добавить"), [{"op": "say", "text": "Добавить"}])

    def test_launch(self):
        self.assertEqual(command("открой блокнот", []), [{"op": "launch", "app": "notepad"}])
        self.assertEqual(command("запусти приложение калькулятор", []), [{"op": "launch", "app": "calc"}])

    def test_ambiguity(self):
        with self.assertRaises(ValueError):
            resolve("добавить", [item("Добавить", 10), item("Добавить", 50)])
        with self.assertRaises(ValueError):
            resolve("добавить", [item("Добавить запись", 10), item("Добавить группу", 50)])
        self.assertEqual(resolve("добавить", [item("Добавить", 10), item("Добавить", 10, "Text")])["x"], 10)
        self.assertEqual(resolve("Добавить", [item("Добавить", 10), item("Не добавить", 50)])["x"], 10)
        with self.assertRaises(ValueError):
            command("нажми удалить", [item("Удалить всё", 15)])
        self.assertEqual(resolve("Сохранить", [item("Сохранить  Ctrl+S", 55)])["x"], 55)

    def test_role_and_label(self):
        controls = [item("Поиск", 10), item("Поиск", 20, "Edit"), item("Номер телефона", 30)]
        self.assertEqual(command("покажи поле Поиск", controls)[0]["x"], 20)
        self.assertEqual(command("нажми кнопку поиск", controls)[0]["x"], 10)
        self.assertEqual(command("нажми поле ввода", controls)[0]["x"], 20)
        self.assertEqual(command("покажи номер телефона", controls)[0]["x"], 30)
        self.assertEqual(command("покажи мне где находится поле заметки")[0]["x"], 110)
        self.assertEqual(command("нажми поиск", controls[:1])[0]["op"], "click")

    def test_text_chains(self):
        self.assertEqual(command("напиши завтра потом приду,затем нажми Ввод"),
                         [{"op": "type", "text": "завтра потом приду"}, {"op": "key", "key": "enter"}])
        self.assertEqual(command("нажми поле заметки потом напиши А потом нажми ввод"),
                         [{"op": "click", "x": 110, "y": 45, "label": "Поле заметки"},
                          {"op": "type", "text": "А"}, {"op": "key", "key": "enter"}])
        self.assertEqual(command("Напиши " + " " * 1999 + "Я")[0]["text"], " " * 1999 + "Я")

    def test_reject(self):
        for bad in ("", "луч", "запусти powershell", "открой C:\\test", "нажми ctrl+v", "нажми win+r",
                    "нажми не знаю", "нажми номер 0", "нажми номер одиннадцать", "покажи", "нажми",
                    "прокрути вниз на 0", "прокрути вверх на 11", "Нажми а", "открой блокнот затем нажми ввод"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                command(bad)
        with self.assertRaises(ValueError):
            command("нажми Добавить", [item("Добавить", 642)])


if __name__ == "__main__":
    unittest.main()
