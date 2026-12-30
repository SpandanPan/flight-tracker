import time


def say_hello():
    time.sleep(2)
    print("Hello World!")


def say_good_bye():
    time.sleep(2)
    print("GoodBye World!")


start = time.time()
say_hello()
say_good_bye()
total = time.time() - start
print(f"Total time for this version: {total:.2f} seconds")
