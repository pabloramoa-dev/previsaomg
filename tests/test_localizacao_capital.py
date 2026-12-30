"""Localização dos Reels: capital fixa e recusa que não impede a publicação."""
import json
import unittest

import localizacao_capital as lc

CORPO = {"media_type": "REELS", "caption": "x"}


class Resp:
    def __init__(self, status, erro):
        self.status_code, self._erro = status, erro

    def json(self):
        return {"error": self._erro}


class ErroHTTP(OSError):
    def __init__(self, resposta):
        super().__init__("400 Client Error")
        self.response = resposta


class LocalizacaoTest(unittest.TestCase):
    def rodar(self, erro=None, corpo=CORPO):
        enviados = []

        def criador(c):
            enviados.append(c)
            if erro is not None and "location_id" in c:
                raise erro
            return {"id": "9"}
        return lc.criar(criador, corpo), enviados

    def test_envia_capital(self):
        r, enviados = self.rodar()
        self.assertEqual(r["id"], "9")
        self.assertEqual([c["location_id"] for c in enviados], [lc.ID])
        self.assertNotIn("location_id", CORPO)

    def test_story_nao_leva(self):
        _, enviados = self.rodar(corpo={"media_type": "STORIES"})
        self.assertNotIn("location_id", enviados[0])

    def test_recusa_segue_sem_localizacao(self):
        for erro in (RuntimeError("Meta: Invalid parameter"), RuntimeError("Meta HTTP 400 code 100"),
                     RuntimeError("Meta HTTP 400 (código 100)"), RuntimeError("Meta: HTTP 400, código 100"),
                     RuntimeError("Meta HTTP 400 em POST x: OAuthException 100 Invalid parameter"),
                     SystemExit("erro HTTP 400\n" + json.dumps({"error": {"code": 100}})),
                     ErroHTTP(Resp(400, {"code": 100, "message": "Invalid parameter"}))):
            with self.subTest(erro=str(erro)):
                r, enviados = self.rodar(erro)
                self.assertEqual((r["id"], len(enviados)), ("9", 2))
                self.assertNotIn("location_id", enviados[1])

    def test_erro_de_conta_ou_rede_nao_repete(self):
        for erro in (RuntimeError("Meta: Error validating access token"), RuntimeError("Meta HTTP 400 code 190"),
                     RuntimeError("Meta HTTP 400 (código 368)"), RuntimeError("Meta: Application request limit reached"),
                     SystemExit("erro HTTP 401\n{}"), ErroHTTP(Resp(429, {"code": 4})),
                     OSError("connection reset"), ValueError("Container inválido")):
            with self.subTest(erro=str(erro)):
                with self.assertRaises(type(erro)):
                    self.rodar(erro)


if __name__ == "__main__":
    unittest.main()
