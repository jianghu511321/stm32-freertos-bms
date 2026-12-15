CC ?= cc
CFLAGS ?= -O2 -Wall -Wextra -Wpedantic

.PHONY: check shared clean

check: test_bms_pack
	./test_bms_pack

shared: libbms.so

test_bms_pack: bms_pack.c bms_pack.h test_bms_pack.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c99 $(LDFLAGS) bms_pack.c test_bms_pack.c -o $@

libbms.so: bms_pack.c bms_pack.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c99 -fPIC -shared $(LDFLAGS) bms_pack.c -o $@

clean:
	$(RM) test_bms_pack libbms.so
