"""Dicas práticas do quadro, só com o que a coleta trouxe."""
import math

def number(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def tips(locations):
    """Sem conselhos na previsão de rotina; avisos oficiais têm roteiro próprio."""
    return []
