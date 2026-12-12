"""Doctor mode's words (fleet/doctor/commands.py): phrase tables."""
import unittest

from fleet.doctor.commands import parse_doctor
from fleet.voice import grammar


def act(text):
    i = parse_doctor(text)
    return i.action if i else None


class Words(unittest.TestCase):
    def test_table(self):
        table = {
            "image this": "photo", "Image that.": "photo", "doctor, image this": "photo", "take a picture": "photo",
            "hey doctor take a photo of this": "photo", "snap this": "photo", "picture": "photo",
            "video this": "video", "video that": "video", "take a video": "video", "record this": "video",
            "doctor video this for twenty seconds": "video", "film this": "video",
            "start video": "video_start", "start vid": "video_start", "start recording": "video_start",
            "doctor, start the video": "video_start", "begin filming": "video_start",
            "stop video": "video_stop", "stop vid": "video_stop", "stop recording": "video_stop",
            "Doctor, stop the video.": "video_stop", "end the recording": "video_stop", "stop filming": "video_stop",
            "audio this": "audio", "audio that": "audio", "record the sound": "audio", "listen to this": "audio",
            "start audio": "audio_start", "start sound recording": "audio_start",
            "stop audio": "audio_stop", "stop the sound recording": "audio_stop",
            "note the wire was loose": "note", "add a note: reseated it": "note", "voice note check tomorrow": "note",
            "doctor note on number three it was the header": "note",
            "photo of yoon-pi": "fred_photo", "take a picture of baran pi": "fred_photo",
            "doctor on": "session_on", "start doctor mode": "session_on",
            "doctor off": "session_off", "end session": "session_off",
        }
        for text, want in table.items():
            self.assertEqual(act(text), want, text)

    def test_not_doctor_lines_fall_through(self):
        for text in ("stop", "stop all", "stop everything", "stop hung-pi", "emergency stop", "doctor stop all",
                     "doctor, stop", "fan to 40 percent on isaac-pi", "what's the temperature on baran-pi",
                     "slow down the winding", "undo", "help", "yes", "", "doctor", "start hung-pi",
                     "what does the picture show", "stop the fan"):
            self.assertIsNone(parse_doctor(text), text)

    def test_stop_lines_still_stop_all_in_the_fred_grammar(self):
        self.assertIsNone(parse_doctor("stop"))
        self.assertEqual(grammar.parse("stop").intent.action, "stop_all")

    def test_details(self):
        i = parse_doctor("video this for 20 seconds without sound")
        self.assertEqual((i.action, i.seconds, i.sound), ("video", 20.0, False))
        i = parse_doctor("doctor, video this for two minutes")
        self.assertEqual((i.action, i.seconds), ("video", 120.0))
        i = parse_doctor("start silent video")
        self.assertEqual((i.action, i.sound), ("video_start", False))
        i = parse_doctor("image this for baran-pi")
        self.assertEqual((i.action, i.machine), ("photo", "baran-pi"))
        i = parse_doctor("photo of yoon pi")
        self.assertEqual((i.action, i.machine), ("fred_photo", "yoon-pi"))
        self.assertTrue(parse_doctor("video this").sound)
        self.assertIsNone(parse_doctor("video this").seconds)

    def test_notes_keep_their_words(self):
        i = parse_doctor("Doctor, note: Thermistor wire loose at the header, reseated.")
        self.assertEqual((i.action, i.item_no, i.text), ("note", None, "Thermistor wire loose at the header, reseated"))
        i = parse_doctor("note on number 3: Stop the fan first, then image this")
        self.assertEqual((i.item_no, i.text), (3, "Stop the fan first, then image this"))
        i = parse_doctor("add a note on item twelve baran-pi reads 11 degrees")
        self.assertEqual((i.item_no, i.text), (12, "baran-pi reads 11 degrees"))
        i = parse_doctor("note")
        self.assertEqual((i.action, i.text), ("note", ""))
        i = parse_doctor("note for hung, check the spool")       # "for hung" is not an item number
        self.assertEqual((i.item_no, i.text), (None, "for hung, check the spool"))


if __name__ == "__main__":
    unittest.main()
