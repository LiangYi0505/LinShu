"""Discover-and-connect contracts shared by optional feature modules."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Iterable

@dataclass(frozen=True)
class Capability:
    id: str
    title: str
    version: int = 1
    category: str = '本地服务'
    description: str = ''

class Connector(Protocol):
    id: str
    def discover(self) -> Iterable[Any]: ...
    def connect(self, endpoint: Any) -> Any: ...
    def capabilities(self, session: Any) -> Mapping[str,Any]: ...
    def health(self, session: Any) -> Mapping[str,Any]: ...

@dataclass(frozen=True)
class Tool:
    title: str
    action: str
    descriptor: Mapping[str,Any]

class Registry:
    """One lookup, predictable module order, no eager third-party imports."""
    def __init__(self): self._items={}
    def register(self, module):
        key=module.id
        if not isinstance(key,str) or not key.isascii() or not key.replace('-','').replace('_','').isalnum() or key in self._items:
            raise ValueError('模块 ID 无效或重复')
        self._items[key]=module
        return module
    def get(self,key): return self._items.get(key)
    def all(self): return tuple(self._items[k] for k in sorted(self._items))

class Module:
    def __init__(self,id,title,category,description,*,settings=()):
        self.id=id; self.title=title; self.category=category
        self.description=description; self.settings=tuple(settings)
    def describe(self):
        return {'id':self.id,'title':self.title,'category':self.category,
                'description':self.description,'settings':self.settings}
