import os


def calc(expr):
    try:
        return eval(expr)
    except:
        return None
