from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


class ServiceContainer:
    def __init__(self):
        self._singletons: dict[type, Any] = {}
        self._factories: dict[type, Callable[[], Any]] = {}

    def register_singleton(self, interface: type[T], instance: T) -> None:
        self._singletons[interface] = instance

    def register_factory(self, interface: type[T], factory: Callable[[], T]) -> None:
        self._factories[interface] = factory

    def resolve(self, interface: type[T]) -> T:
        if interface in self._singletons:
            return self._singletons[interface]
        if interface in self._factories:
            instance = self._factories[interface]()
            self._singletons[interface] = instance
            return instance
        raise KeyError(f"No registration for {interface}")

    def has(self, interface: type) -> bool:
        return interface in self._singletons or interface in self._factories

    def clear(self) -> None:
        self._singletons.clear()
        self._factories.clear()


_default_container: ServiceContainer | None = None


def get_container() -> ServiceContainer:
    global _default_container
    if _default_container is None:
        _default_container = ServiceContainer()
    return _default_container


def set_container(container: ServiceContainer) -> None:
    global _default_container
    _default_container = container
