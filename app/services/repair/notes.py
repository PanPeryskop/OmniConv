class Notes(list):
    def add(self, code, count=1, **details):
        if count:
            self.append({'code': code, 'count': count, **details})

    def codes(self):
        return [note['code'] for note in self]
