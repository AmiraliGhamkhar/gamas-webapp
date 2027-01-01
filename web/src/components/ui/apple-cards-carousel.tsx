"use client";
import React, {
  useCallback,
  useEffect,
  useRef,
  useState,
  createContext,
  useContext,
  type ImgHTMLAttributes,
} from "react";
import {
  IconArrowNarrowLeft,
  IconArrowNarrowRight,
  IconX,
} from "@tabler/icons-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { cn } from "../../lib/utils";
import { Skeleton } from "./skeleton";
import { useOutsideClick } from "../../hooks/use-outside-click";

interface CarouselProps {
  items: React.ReactElement[];
  initialScroll?: number;
}

export type CardData = {
  src: string;
  title: string;
  category: string;
  content: React.ReactNode;
};

export const CarouselContext = createContext<{
  onCardClose: (index: number) => void;
  currentIndex: number;
  hoveredIndex: number | null;
  setHoveredIndex: React.Dispatch<React.SetStateAction<number | null>>;
}>({
  onCardClose: () => {},
  currentIndex: 0,
  hoveredIndex: null,
  setHoveredIndex: () => {},
});

export const Carousel = ({ items, initialScroll = 0 }: CarouselProps) => {
  const carouselRef = React.useRef<HTMLDivElement>(null);
  const [canScrollLeft, setCanScrollLeft] = React.useState(false);
  const [canScrollRight, setCanScrollRight] = React.useState(true);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const prefersReducedMotion = useReducedMotion();

  const checkScrollability = () => {
    const el = carouselRef.current;
    if (!el) return;
    const { scrollLeft, scrollWidth, clientWidth } = el;
    const maxScroll = Math.max(0, scrollWidth - clientWidth);
    const isRtl =
      typeof window !== "undefined" &&
      window.getComputedStyle(el).direction === "rtl";

    if (isRtl) {
      const scrolled = Math.abs(scrollLeft);
      setCanScrollRight(scrolled > 2);
      setCanScrollLeft(scrolled < maxScroll - 2);
    } else {
      setCanScrollLeft(scrollLeft > 2);
      setCanScrollRight(scrollLeft < maxScroll - 2);
    }
  };

  useEffect(() => {
    if (carouselRef.current) {
      carouselRef.current.scrollLeft = initialScroll;
      checkScrollability();
    }
  }, [initialScroll, items.length]);

  const scrollLeft = () => {
    if (carouselRef.current) {
      carouselRef.current.scrollBy({
        left: -340,
        behavior: prefersReducedMotion ? "auto" : "smooth",
      });
    }
  };

  const scrollRight = () => {
    if (carouselRef.current) {
      carouselRef.current.scrollBy({
        left: 340,
        behavior: prefersReducedMotion ? "auto" : "smooth",
      });
    }
  };

  const handleCardClose = (index: number) => {
    const el = carouselRef.current;
    if (el) {
      const cardWidth = isMobile() ? 230 : 384; // (md:w-96)
      const gap = isMobile() ? 4 : 8;
      const isRtl =
        typeof window !== "undefined" &&
        window.getComputedStyle(el).direction === "rtl";
      const scrollPosition = (cardWidth + gap) * (index + 1);
      el.scrollTo({
        left: isRtl ? -scrollPosition : scrollPosition,
        behavior: prefersReducedMotion ? "auto" : "smooth",
      });
      setCurrentIndex(index);
    }
  };

  const isMobile = () => {
    return typeof window !== "undefined" && window.innerWidth < 768;
  };

  return (
    <CarouselContext.Provider
      value={{
        onCardClose: handleCardClose,
        currentIndex,
        hoveredIndex,
        setHoveredIndex,
      }}
    >
      <div className="relative w-full">
        <div
          className="flex w-full overflow-x-scroll overscroll-x-auto scroll-smooth py-10 [scrollbar-width:none] md:py-16"
          ref={carouselRef}
          onScroll={checkScrollability}
          onMouseLeave={() => setHoveredIndex(null)}
        >
          <div
            className={cn(
              "apple-carousel-edge pointer-events-none absolute right-0 z-[1000] h-auto w-[5%] overflow-hidden",
            )}
          />

          <div
            className={cn(
              "flex flex-row justify-start gap-4 px-4",
              "mx-auto max-w-7xl",
            )}
          >
            {items.map((item, index) => (
              <motion.div
                initial={
                  prefersReducedMotion
                    ? { opacity: 1, y: 0 }
                    : { opacity: 0, y: 20 }
                }
                animate={{
                  opacity: 1,
                  y: 0,
                  transition: prefersReducedMotion
                    ? { duration: 0 }
                    : {
                        duration: 0.5,
                        delay: 0.2 * index,
                        ease: "easeOut",
                      },
                }}
                key={"card" + index}
                className="rounded-3xl last:pe-[5%] md:last:pe-[18%]"
              >
                {item}
              </motion.div>
            ))}
          </div>
        </div>
        <div className="mx-auto flex max-w-7xl justify-end gap-2 px-4">
          <button
            type="button"
            aria-label="اسکرول به راست"
            className="relative z-40 flex h-10 w-10 items-center justify-center rounded-full border border-line2 bg-surface2 text-text transition hover:border-brand disabled:opacity-40"
            onClick={scrollRight}
            disabled={!canScrollRight}
          >
            <IconArrowNarrowRight className="h-5 w-5" />
          </button>
          <button
            type="button"
            aria-label="اسکرول به چپ"
            className="relative z-40 flex h-10 w-10 items-center justify-center rounded-full border border-line2 bg-surface2 text-text transition hover:border-brand disabled:opacity-40"
            onClick={scrollLeft}
            disabled={!canScrollLeft}
          >
            <IconArrowNarrowLeft className="h-5 w-5" />
          </button>
        </div>
      </div>
    </CarouselContext.Provider>
  );
};

export const Card = ({
  card,
  index,
  layout = false,
}: {
  card: CardData;
  index: number;
  layout?: boolean;
}) => {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const { onCardClose, hoveredIndex, setHoveredIndex } =
    useContext(CarouselContext);
  const prefersReducedMotion = useReducedMotion();

  const isDimmed = hoveredIndex !== null && hoveredIndex !== index;
  const isFocused = hoveredIndex === index;

  const handleClose = useCallback(() => {
    setOpen(false);
    onCardClose(index);
  }, [onCardClose, index]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        handleClose();
      }
    }

    if (open) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "auto";
    }

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "auto";
    };
  }, [open, handleClose]);

  useOutsideClick(containerRef, () => {
    if (open) handleClose();
  });

  const handleOpen = () => {
    setHoveredIndex(null);
    setOpen(true);
  };

  return (
    <>
      <AnimatePresence>
        {open && (
          <div className="fixed inset-0 z-50 h-screen overflow-auto">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={prefersReducedMotion ? { duration: 0 } : undefined}
              className="apple-carousel-backdrop fixed inset-0 h-full w-full"
            />
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={prefersReducedMotion ? { duration: 0 } : undefined}
              ref={containerRef}
              layoutId={layout ? `card-${card.title}` : undefined}
              className="relative z-[60] mx-auto my-10 h-fit max-w-4xl rounded-3xl border border-line2 bg-surface p-6 font-sans md:p-10"
            >
              <button
                type="button"
                aria-label="بستن"
                className="sticky top-4 ms-auto flex h-9 w-9 items-center justify-center rounded-full bg-primary text-onPrimary transition hover:bg-primaryHover"
                onClick={handleClose}
              >
                <IconX className="h-5 w-5" />
              </button>
              <motion.p
                layoutId={layout ? `category-${card.title}` : undefined}
                className="apple-carousel-category text-sm font-semibold"
              >
                {card.category}
              </motion.p>
              <motion.p
                layoutId={layout ? `title-${card.title}` : undefined}
                className="mt-3 text-2xl font-bold text-text md:text-4xl"
              >
                {card.title}
              </motion.p>
              <div className="py-8">{card.content}</div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
      <motion.button
        type="button"
        layoutId={layout ? `card-${card.title}` : undefined}
        onClick={handleOpen}
        onMouseEnter={() => setHoveredIndex(index)}
        onMouseLeave={() => setHoveredIndex(null)}
        onFocus={() => setHoveredIndex(index)}
        onBlur={() => setHoveredIndex(null)}
        className={cn(
          "apple-carousel-card relative z-10 flex h-80 w-60 flex-col items-start justify-between overflow-hidden rounded-3xl border bg-surface text-start transition-all duration-300 ease-out md:h-[36rem] md:w-96",
          isFocused ? "border-brand/70" : "border-line2",
          isDimmed && !prefersReducedMotion && "blur-sm scale-[0.98] opacity-75",
        )}
      >
        <div className="apple-carousel-scrim pointer-events-none absolute inset-x-0 top-0 z-30 h-full" />
        <div className="relative z-40 p-6 md:p-8">
          <motion.p
            layoutId={layout ? `category-${card.category}` : undefined}
            className="apple-carousel-category text-start font-sans text-xs font-semibold md:text-sm"
          >
            {card.category}
          </motion.p>
          <motion.p
            layoutId={layout ? `title-${card.title}` : undefined}
            className="mt-2 max-w-xs text-start font-sans text-lg font-bold [text-wrap:balance] text-text md:text-2xl"
          >
            {card.title}
          </motion.p>
        </div>

        {/* Focus Cards bottom reveal overlay on hover/focus */}
        <div
          className={cn(
            "carousel-focus-overlay pointer-events-none relative z-40 flex w-full items-end px-6 pb-6 pt-12 transition-opacity duration-300 md:px-8 md:pb-8",
            isFocused ? "opacity-100" : "opacity-0",
          )}
        >
          <span className="focus-card-title text-sm font-semibold md:text-base">
            {card.category} · مشاهدهٔ جزئیات
          </span>
        </div>

        <BlurImage
          src={card.src}
          alt={card.title}
          className="absolute inset-0 z-10 object-cover"
        />
      </motion.button>
    </>
  );
};

export interface BlurImageProps extends ImgHTMLAttributes<HTMLImageElement> {
  fill?: boolean;
}

export const BlurImage = ({
  height,
  width,
  src,
  className,
  alt,
  fill: _fill,
  ...rest
}: BlurImageProps) => {
  const [isLoading, setLoading] = useState(true);
  return (
    <>
      {isLoading && (
        <Skeleton className="pointer-events-none absolute inset-0 z-10 rounded-none" />
      )}
      <img
        className={cn(
          "h-full w-full transition duration-300",
          isLoading ? "opacity-0 blur-sm" : "opacity-100 blur-0",
          className,
        )}
        onLoad={() => setLoading(false)}
        onError={() => setLoading(false)}
        src={src}
        width={width}
        height={height}
        loading="lazy"
        decoding="async"
        alt={alt ? alt : "تصویر ویژگی گاماس"}
        {...rest}
      />
    </>
  );
};
