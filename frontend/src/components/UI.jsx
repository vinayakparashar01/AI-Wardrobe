import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  Camera,
  Check,
  Heart,
  Image as ImageIcon,
  MoreHorizontal,
  RotateCw,
  Search,
  Sparkles,
  UploadCloud,
  X,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api, getImageUrl } from "../api";
import { CATEGORIES, getCategoryInfo } from "../constants";

export function PageHeader({ eyebrow, title, subtitle, action }) {
  return (
    <div className="page-header">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export function Button({ children, variant = "primary", icon, ...props }) {
  return (
    <button className={`button button-${variant}`} {...props}>
      {icon}
      {children}
    </button>
  );
}

export function BackButton({ to, label, onClick }) {
  const navigate = useNavigate();
  const handleClick = onClick || (() => (to ? navigate(to) : navigate(-1)));

  return (
    <button type="button" className="back-button" onClick={handleClick}>
      <ArrowLeft size={16} />
      <span>{label || "Back"}</span>
    </button>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder = "Search…",
  onClear,
  size = "normal",
  className = "",
}) {
  return (
    <div className={`search-input-wrapper search-${size} ${className}`}>
      <Search size={size === "small" ? 15 : 17} className="search-icon" />
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
      />
      {value && (
        <button
          type="button"
          className="search-clear-btn"
          onClick={() => {
            if (onClear) onClear();
            else onChange("");
          }}
          aria-label="Clear search"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

export function ErrorAlert({ message, onRetry, onDismiss }) {
  if (!message) return null;
  return (
    <div className="error-alert-banner">
      <div className="error-alert-content">
        <AlertCircle size={18} className="error-icon" />
        <span>{message}</span>
      </div>
      <div className="error-alert-actions">
        {onRetry && (
          <button type="button" onClick={onRetry} className="error-retry-btn">
            <RotateCw size={13} /> Try again
          </button>
        )}
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="error-dismiss-btn"
            aria-label="Dismiss error"
          >
            <X size={15} />
          </button>
        )}
      </div>
    </div>
  );
}

export function Modal({
  isOpen,
  onClose,
  eyebrow,
  title,
  maxWidth = "520px",
  children,
}) {
  useEffect(() => {
    if (!isOpen) return;

    function handleKeyDown(e) {
      if (e.key === "Escape") {
        onClose();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    document.body.style.overflow = "hidden";

    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = "";
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <div
        className="modal"
        style={{ maxWidth }}
        onMouseDown={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="modal-head">
          <div>
            {eyebrow && <div className="eyebrow">{eyebrow}</div>}
            <h2>{title}</h2>
          </div>
          <button
            type="button"
            className="modal-close-btn"
            onClick={onClose}
            aria-label="Close modal"
          >
            <X size={18} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function ClothingImage({
  item,
  size = "md",
  className = "",
  showBadge = false,
}) {
  const [imageError, setImageError] = useState(false);
  const categoryInfo = getCategoryInfo(item?.category);
  const IconComponent = categoryInfo?.icon || ImageIcon;
  const imageUrl = getImageUrl(item?.image_url);

  // If item has a color, generate a subtle background tint
  const colorStr = (item?.color || "").toLowerCase();
  let tintBg = "#f7f2f1";
  if (colorStr.includes("white")) tintBg = "#fcfbfa";
  else if (colorStr.includes("black")) tintBg = "#242223";
  else if (colorStr.includes("blue") || colorStr.includes("navy")) tintBg = "#edf3fa";
  else if (colorStr.includes("beige") || colorStr.includes("khaki")) tintBg = "#f8f4ec";
  else if (colorStr.includes("grey") || colorStr.includes("gray")) tintBg = "#eeeeee";
  else if (colorStr.includes("brown")) tintBg = "#f6ede8";
  else if (colorStr.includes("green") || colorStr.includes("olive")) tintBg = "#eef4ed";

  const isDarkBg = colorStr.includes("black");

  return (
    <div
      className={`clothing-image-box size-${size} ${className}`}
      style={{
        backgroundColor: !imageUrl || imageError ? tintBg : undefined,
      }}
    >
      {imageUrl && !imageError ? (
        <img
          src={imageUrl}
          alt={item?.name || "Clothing piece"}
          onError={() => setImageError(true)}
          loading="lazy"
        />
      ) : (
        <div
          className="clothing-image-fallback"
          style={{ color: isDarkBg ? "#e8e5e6" : "#887b7a" }}
        >
          <IconComponent size={size === "lg" ? 56 : size === "sm" ? 22 : 36} />
          {size === "lg" && <span>{item?.name || "No photo available"}</span>}
        </div>
      )}
      {showBadge && categoryInfo && (
        <span className="clothing-slot-pill">{categoryInfo.shortLabel}</span>
      )}
    </div>
  );
}

export function ClothingCard({ item, onClick, onSelect, isSelected = false }) {
  const navigate = useNavigate();
  const handleClick = onClick || (() => navigate(`/wardrobe/${item.id}`));

  return (
    <article
      className={`clothing-card ${isSelected ? "selected" : ""}`}
      onClick={handleClick}
    >
      <div className="clothing-image">
        <ClothingImage item={item} size="full" />
      </div>
      <div className="card-info">
        <div>
          <h3>{item.name}</h3>
          <p>
            {item.category} · {item.color}
          </p>
        </div>
        {onSelect ? (
          <div className={`card-check ${isSelected ? "checked" : ""}`}>
            {isSelected && <Check size={14} />}
          </div>
        ) : (
          <MoreHorizontal size={18} className="card-more" />
        )}
      </div>
    </article>
  );
}

export function OutfitCard({
  outfit,
  clothesMap = {},
  onUpdate,
  variant = "default",
}) {
  const navigate = useNavigate();
  const [isFavorite, setIsFavorite] = useState(outfit.is_favorite);
  const [busy, setBusy] = useState(false);

  // Resolve pieces from clothesMap if available
  const pieces = (outfit.clothing_item_ids || [])
    .map((id) => (typeof id === "object" ? id : clothesMap[id]))
    .filter(Boolean);

  const pieceCount = outfit.clothing_item_ids?.length ?? pieces.length;
  const isIncomplete =
    outfit.is_complete === false ||
    (outfit.clothing_item_ids && outfit.clothing_item_ids.length < 2) ||
    pieces.length < 2;

  const toggleFavorite = async (e) => {
    e.stopPropagation();
    if (busy) return;
    setBusy(true);

    const nextState = !isFavorite;
    setIsFavorite(nextState);

    try {
      const updated = await api.updateOutfit(outfit.id, {
        is_favorite: nextState,
      });
      if (onUpdate) onUpdate(updated);
    } catch {
      setIsFavorite(!nextState); // revert
    } finally {
      setBusy(false);
    }
  };

  const handleCardClick = () => {
    navigate(`/outfits/${outfit.id}`);
  };

  // Compact card (used on Home page)
  if (variant === "compact") {
    return (
      <article className="outfit-card outfit-card-compact" onClick={handleCardClick}>
        <div className="outfit-collage-box">
          {pieces.length > 0 ? (
            <div
              className={`outfit-collage-grid count-${Math.min(pieces.length, 4)}`}
            >
              {pieces.slice(0, 4).map((p, idx) => (
                <div key={p.id || idx} className="collage-tile">
                  <ClothingImage item={p} size="sm" />
                </div>
              ))}
            </div>
          ) : (
            <div className="collage-empty">
              <span>{pieceCount} pieces</span>
            </div>
          )}
        </div>
        <div className="card-info">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", justifyContent: "space-between" }}>
              <h3>{outfit.name}</h3>
              {isIncomplete && (
                <span
                  style={{
                    fontSize: "10px",
                    fontWeight: "700",
                    background: "#fef3c7",
                    color: "#92400e",
                    padding: "2px 6px",
                    borderRadius: "10px",
                    border: "1px solid #fde68a",
                  }}
                >
                  Incomplete
                </span>
              )}
            </div>
            <p>{outfit.description || "Saved combination"}</p>
          </div>
        </div>
      </article>
    );
  }

  // Full default card (used on Outfits page)
  return (
    <article className="outfit-card" onClick={handleCardClick}>
      <div className="outfit-visual-modern">
        <span
          className="outfit-count-pill"
          style={
            isIncomplete
              ? { background: "#fffbeb", color: "#b45309", border: "1px solid #fde68a" }
              : undefined
          }
        >
          {isIncomplete
            ? `⚠️ Incomplete (${pieceCount} piece${pieceCount === 1 ? "" : "s"})`
            : `${pieceCount} pieces`}
        </span>

        {pieces.length > 0 ? (
          <div
            className={`outfit-collage-grid count-${Math.min(pieces.length, 4)}`}
          >
            {pieces.slice(0, 4).map((p, idx) => (
              <div key={p.id || idx} className="collage-tile">
                <ClothingImage item={p} size="sm" />
                <span className="tile-name">{p.name}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="collage-empty">
            <span>{pieceCount} pieces</span>
          </div>
        )}

        <button
          className="card-heart-btn"
          onClick={toggleFavorite}
          aria-label={isFavorite ? "Remove favorite" : "Add to favorites"}
        >
          <Heart
            className={isFavorite ? "liked" : ""}
            size={18}
            fill={isFavorite ? "currentColor" : "none"}
          />
        </button>
      </div>

      <div className="card-info">
        <div>
          <h3>{outfit.name}</h3>
          <p>{outfit.description || "Saved look from your wardrobe"}</p>
        </div>
      </div>
    </article>
  );
}

function dataUrlToFile(dataUrl, filename = "processed-garment.png") {
  if (!dataUrl || typeof dataUrl !== "string" || !dataUrl.includes(",")) {
    return null;
  }
  const [header, base64Data] = dataUrl.split(",", 2);
  const mimeMatch = header?.match(/data:(.*?);base64/);
  const mimeType = mimeMatch ? mimeMatch[1] : "image/png";
  const binary = atob(base64Data);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new File([bytes], filename, { type: mimeType });
}

function formatAttributeList(value) {
  if (Array.isArray(value)) {
    return value.join(", ");
  }
  return typeof value === "string" ? value : "";
}

function parseAttributeList(value) {
  if (Array.isArray(value)) {
    const cleaned = value.map((item) => String(item).trim()).filter(Boolean);
    return cleaned.length ? cleaned : null;
  }
  if (typeof value !== "string") return null;
  const cleaned = value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  return cleaned.length ? cleaned : null;
}

export function ClothingForm({
  initialValues = {},
  onSubmit,
  onCancel,
  submitLabel = "Save Piece",
  busy = false,
  error = "",
  enableAiAnalysis = false,
}) {
  const initialAiDetails = initialValues.ai_details || null;
  const [name, setName] = useState(initialValues.name || "");
  const [category, setCategory] = useState(initialValues.category || "Upper");
  const [color, setColor] = useState(initialValues.color || "");
  const [imageFile, setImageFile] = useState(null);
  const [imagePreview, setImagePreview] = useState(
    initialValues.image_url ? getImageUrl(initialValues.image_url) : null
  );
  const [removeImage, setRemoveImage] = useState(false);
  const [fileError, setFileError] = useState("");

  // AI Add-Clothing states (unused in Edit Clothing mode)
  const [originalImageFile, setOriginalImageFile] = useState(null);
  const [originalImagePreview, setOriginalImagePreview] = useState(null);
  const [processedImageFile, setProcessedImageFile] = useState(null);
  const [processedImagePreview, setProcessedImagePreview] = useState(null);
  const [backgroundRemoved, setBackgroundRemoved] = useState(false);
  const [backgroundNotice, setBackgroundNotice] = useState("");
  const [aiStatus, setAiStatus] = useState("idle"); // idle | analyzing | success | rejected | error | manual
  const [aiError, setAiError] = useState("");
  const [aiDetailsExpanded, setAiDetailsExpanded] = useState(Boolean(initialAiDetails));
  const [baseAiDetails, setBaseAiDetails] = useState(initialAiDetails);

  // Editable AI-detected attributes
  const [secondaryColors, setSecondaryColors] = useState(
    formatAttributeList(initialAiDetails?.secondary_colors)
  );
  const [pattern, setPattern] = useState(initialAiDetails?.pattern || "");
  const [fit, setFit] = useState(initialAiDetails?.fit || "");
  const [sleeveLength, setSleeveLength] = useState(initialAiDetails?.sleeve_length || "");
  const [neckline, setNeckline] = useState(initialAiDetails?.neckline || "");
  const [material, setMaterial] = useState(initialAiDetails?.material || "");
  const [distinctiveDetails, setDistinctiveDetails] = useState(
    formatAttributeList(initialAiDetails?.distinctive_details)
  );
  const [description, setDescription] = useState(initialAiDetails?.description || "");
  const [garmentPresentation, setGarmentPresentation] = useState(
    initialAiDetails?.garment_presentation || ""
  );

  // Camera capture states
  const [cameraOpen, setCameraOpen] = useState(false);
  const [cameraStarting, setCameraStarting] = useState(false);
  const [cameraError, setCameraError] = useState("");
  const videoRef = useRef(null);
  const cameraStreamRef = useRef(null);
  const galleryInputRef = useRef(null);
  const mobileCameraInputRef = useRef(null);
  const analysisInFlightRef = useRef(false);
  const analysisRunIdRef = useRef(0);
  const hasProcessedResultRef = useRef(false);

  const quickColors = [
    { name: "Black", hex: "#1f1d1d" },
    { name: "White", hex: "#ffffff", border: true },
    { name: "Navy Blue", hex: "#1e3a5f" },
    { name: "Beige", hex: "#d8c4b6" },
    { name: "Grey", hex: "#9e9e9e" },
    { name: "Brown", hex: "#7a5230" },
    { name: "Olive", hex: "#556b2f" },
  ];

  const stopCameraStream = () => {
    if (cameraStreamRef.current) {
      cameraStreamRef.current.getTracks().forEach((track) => track.stop());
      cameraStreamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraOpen(false);
    setCameraStarting(false);
  };

  useEffect(() => {
    return () => {
      if (cameraStreamRef.current) {
        cameraStreamRef.current.getTracks().forEach((track) => track.stop());
        cameraStreamRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (cameraOpen && videoRef.current && cameraStreamRef.current) {
      videoRef.current.srcObject = cameraStreamRef.current;
    }
  }, [cameraOpen]);

  const clearAiAttributes = () => {
    setBaseAiDetails(null);
    setSecondaryColors("");
    setPattern("");
    setFit("");
    setSleeveLength("");
    setNeckline("");
    setMaterial("");
    setDistinctiveDetails("");
    setDescription("");
    setGarmentPresentation("");
    setAiDetailsExpanded(false);
  };

  const applyDetectedAttributes = (attrs) => {
    if (!attrs) return;
    setBaseAiDetails(attrs);
    if (attrs.garment_name) setName(String(attrs.garment_name).slice(0, 100));
    if (attrs.category && ["Upper", "Lower", "Shoes", "Accessories"].includes(attrs.category)) {
      setCategory(attrs.category);
    }
    if (attrs.main_color) setColor(String(attrs.main_color).slice(0, 50));

    setSecondaryColors(formatAttributeList(attrs.secondary_colors));
    setPattern(attrs.pattern || "");
    setFit(attrs.fit || "");
    setSleeveLength(attrs.sleeve_length || "");
    setNeckline(attrs.neckline || "");
    setMaterial(attrs.material || "");
    setDistinctiveDetails(formatAttributeList(attrs.distinctive_details));
    setDescription(attrs.description || "");
    setGarmentPresentation(attrs.garment_presentation || "");
    setAiDetailsExpanded(true);
  };

  const runAiAnalysis = async (fileToAnalyze, previewDataUrl = null) => {
    if (!enableAiAnalysis || !fileToAnalyze || analysisInFlightRef.current) return;

    const currentRunId = ++analysisRunIdRef.current;
    analysisInFlightRef.current = true;
    setAiStatus("analyzing");
    setAiError("");
    setCameraError("");
    setBackgroundNotice("");

    try {
      const result = await api.analyzeClothing(fileToAnalyze);
      if (currentRunId !== analysisRunIdRef.current) return;

      if (!result?.is_valid_garment) {
        setAiStatus("rejected");
        setAiError(
          result?.rejection_reason ||
            "Please upload a clear photo showing one clothing item to add to your wardrobe."
        );
        setProcessedImageFile(null);
        setProcessedImagePreview(null);
        setBackgroundRemoved(false);
        setOriginalImageFile(null);
        setOriginalImagePreview(null);
        setImageFile(null);
        setImagePreview(null);
        return;
      }

      if (result.background_removed && result.processed_image) {
        const whiteBgFile = dataUrlToFile(result.processed_image, "processed-garment.png");
        if (whiteBgFile) {
          hasProcessedResultRef.current = true;
          setProcessedImageFile(whiteBgFile);
          setProcessedImagePreview(result.processed_image);
          setBackgroundRemoved(true);
          setBackgroundNotice("");
          setImageFile(whiteBgFile);
          setImagePreview(result.processed_image);
        } else {
          setProcessedImageFile(null);
          setProcessedImagePreview(null);
          setBackgroundRemoved(false);
          setBackgroundNotice("Original image preserved.");
          setImageFile(fileToAnalyze);
          if (previewDataUrl) setImagePreview(previewDataUrl);
        }
      } else {
        setProcessedImageFile(null);
        setProcessedImagePreview(null);
        setBackgroundRemoved(false);
        setBackgroundNotice(result.background_notice || "Original image preserved.");
        setImageFile(fileToAnalyze);
        if (previewDataUrl) setImagePreview(previewDataUrl);
      }

      applyDetectedAttributes(result.attributes);
      setAiStatus("success");
    } catch (err) {
      if (currentRunId !== analysisRunIdRef.current) return;

      if (err.status === 422) {
        setAiStatus("rejected");
        setAiError(
          err.message ||
            "Please upload a clear photo showing one clothing item to add to your wardrobe."
        );
        setProcessedImageFile(null);
        setProcessedImagePreview(null);
        setBackgroundRemoved(false);
        setOriginalImageFile(null);
        setOriginalImagePreview(null);
        setImageFile(null);
        setImagePreview(null);
      } else if (err.name === "AbortError") {
        setAiStatus("error");
        setAiError(
          "AI image analysis timed out. You can retry analysis or continue with manual entry."
        );
      } else if (err.name === "TypeError") {
        setAiStatus("error");
        setAiError(
          "Could not reach AI service. You can retry analysis or continue with manual entry."
        );
      } else {
        setAiStatus("error");
        setAiError(
          err.message ||
            "AI analysis failed. You can retry analysis or continue with manual entry."
        );
      }
    } finally {
      if (currentRunId === analysisRunIdRef.current) {
        analysisInFlightRef.current = false;
      }
    }
  };

  const processSelectedFile = (file, resetInputEl = null) => {
    setFileError("");
    setCameraError("");
    setAiError("");
    setBackgroundNotice("");
    setBackgroundRemoved(false);
    hasProcessedResultRef.current = false;
    if (enableAiAnalysis) {
      setAiStatus("idle");
    }

    if (!file) {
      setImageFile(null);
      return;
    }

    const MAX_SIZE = 5 * 1024 * 1024; // 5 MB
    const ALLOWED_TYPES = ["image/jpeg", "image/png", "image/webp", "image/jpg"];

    if (!ALLOWED_TYPES.includes(file.type.toLowerCase())) {
      setFileError("Only JPEG, PNG, and WebP images are supported.");
      if (resetInputEl) resetInputEl.value = "";
      return;
    }

    if (file.size > MAX_SIZE) {
      setFileError("File size exceeds the 5 MB limit. Please select a smaller photo.");
      if (resetInputEl) resetInputEl.value = "";
      return;
    }

    setRemoveImage(false);
    setProcessedImageFile(null);
    setProcessedImagePreview(null);
    setImageFile(file);

    const reader = new FileReader();
    reader.onloadend = () => {
      const dataUrl = reader.result;
      if (enableAiAnalysis) {
        setOriginalImagePreview(dataUrl);
      }
      if (!hasProcessedResultRef.current) {
        setImagePreview(dataUrl);
      }
    };
    reader.readAsDataURL(file);

    if (enableAiAnalysis) {
      setOriginalImageFile(file);
      analysisInFlightRef.current = false;
      runAiAnalysis(file);
    }
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0] || null;
    processSelectedFile(file, e.target);
  };

  const handleOpenCamera = async () => {
    setFileError("");
    setCameraError("");
    setAiError("");

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      mobileCameraInputRef.current?.click();
      return;
    }

    setCameraStarting(true);
    try {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
          audio: false,
        });
      } catch (facingErr) {
        if (facingErr.name === "NotAllowedError" || facingErr.name === "PermissionDeniedError") {
          throw facingErr;
        }
        stream = await navigator.mediaDevices.getUserMedia({
          video: true,
          audio: false,
        });
      }
      cameraStreamRef.current = stream;
      setCameraOpen(true);
    } catch (err) {
      if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
        setCameraError(
          "Camera permission was denied. Please allow camera access in your browser settings or upload a photo from your gallery."
        );
      } else if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
        setCameraError(
          "No camera device was detected. Please upload a clothing photo from your gallery."
        );
      } else {
        mobileCameraInputRef.current?.click();
      }
    } finally {
      setCameraStarting(false);
    }
  };

  const handleCapturePhoto = () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) {
      setCameraError("Camera feed is still initializing. Please try again in a moment.");
      return;
    }

    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(
      (blob) => {
        stopCameraStream();
        if (!blob) {
          setCameraError("Could not capture photo from camera. Please try again.");
          return;
        }
        const capturedFile = new File([blob], `camera-garment-${Date.now()}.jpg`, {
          type: "image/jpeg",
        });
        processSelectedFile(capturedFile);
      },
      "image/jpeg",
      0.92
    );
  };

  const handleClearImage = () => {
    analysisRunIdRef.current += 1;
    analysisInFlightRef.current = false;
    hasProcessedResultRef.current = false;
    setImageFile(null);
    setImagePreview(null);
    setOriginalImageFile(null);
    setOriginalImagePreview(null);
    setProcessedImageFile(null);
    setProcessedImagePreview(null);
    setBackgroundRemoved(false);
    setBackgroundNotice("");
    setAiStatus("idle");
    setAiError("");
    setFileError("");
    if (enableAiAnalysis) {
      clearAiAttributes();
    }
    if (galleryInputRef.current) galleryInputRef.current.value = "";
    if (mobileCameraInputRef.current) mobileCameraInputRef.current.value = "";
    if (initialValues.image_url) {
      setRemoveImage(true);
    }
  };

  const handleManualEntrySwitch = () => {
    setAiStatus("manual");
    setAiError("");
    setAiDetailsExpanded(true);
    if (originalImageFile) {
      setImageFile(originalImageFile);
      setImagePreview(originalImagePreview);
    }
  };

  const buildAiDetailsPayload = () => {
    const parsedSecondaryColors = parseAttributeList(secondaryColors);
    const parsedDistinctiveDetails = parseAttributeList(distinctiveDetails);
    const editedFields = {
      secondary_colors: parsedSecondaryColors,
      pattern: pattern.trim() || null,
      fit: fit.trim() || null,
      sleeve_length: sleeveLength.trim() || null,
      neckline: neckline.trim() || null,
      material: material.trim() || null,
      distinctive_details: parsedDistinctiveDetails,
      description: description.trim() || null,
      garment_presentation: garmentPresentation.trim() || null,
    };

    const hasEditedValues = Object.values(editedFields).some((value) =>
      Array.isArray(value) ? value.length > 0 : Boolean(value)
    );

    if (!baseAiDetails && !hasEditedValues) {
      return initialAiDetails ? null : undefined;
    }

    return {
      ...(baseAiDetails || {}),
      ...editedFields,
    };
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (fileError || aiStatus === "analyzing") return;
    const aiDetails = buildAiDetailsPayload();
    onSubmit({
      name,
      category,
      color,
      imageFile: processedImageFile || imageFile || originalImageFile,
      removeImage: removeImage && !imageFile && !processedImageFile && !originalImageFile,
      aiDetails,
    });
  };

  const renderPhotoSection = () => (
    <div>
      <label>Photo</label>
      <div className="image-upload-zone">
        {cameraOpen ? (
          <div className="camera-capture-container">
            <video ref={videoRef} autoPlay playsInline muted className="camera-video-preview" />
            <div className="camera-capture-actions">
              <Button type="button" variant="secondary" onClick={stopCameraStream}>
                Cancel
              </Button>
              <Button type="button" onClick={handleCapturePhoto} icon={<Camera size={16} />}>
                Capture Photo
              </Button>
            </div>
          </div>
        ) : imagePreview ? (
          <div className="upload-preview-wrapper">
            <div
              className={`upload-preview-container ${
                backgroundRemoved && processedImagePreview ? "processed-white-bg" : ""
              }`}
            >
              <img src={imagePreview} alt="Preview" />
              <button
                type="button"
                className="remove-image-btn"
                onClick={handleClearImage}
                title="Remove or choose another photo"
                disabled={busy || aiStatus === "analyzing"}
              >
                <X size={15} />
              </button>
            </div>
            {enableAiAnalysis && (
              <div className="preview-meta-bar">
                {backgroundRemoved && processedImagePreview ? (
                  <span className="ai-badge-pill">
                    <Sparkles size={12} /> Background removed · Pure white
                  </span>
                ) : backgroundNotice ? (
                  <span className="upload-hint">{backgroundNotice}</span>
                ) : (
                  <span className="upload-hint">Original photo selected</span>
                )}
                <button
                  type="button"
                  className="text-action-btn"
                  onClick={handleClearImage}
                  disabled={busy || aiStatus === "analyzing"}
                >
                  Choose another image
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="upload-options-box">
            <label
              className="upload-drop-area"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const droppedFile = e.dataTransfer?.files?.[0] || null;
                if (droppedFile) processSelectedFile(droppedFile);
              }}
            >
              <UploadCloud size={28} className="upload-icon" />
              <span>{enableAiAnalysis ? "Upload from Gallery" : "Click or drop image to upload"}</span>
              <span className="upload-hint">PNG, JPG, WEBP up to 5MB</span>
              <input
                ref={galleryInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={handleFileChange}
                style={{ display: "none" }}
              />
            </label>

            {enableAiAnalysis && (
              <>
                <div className="upload-source-actions">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => galleryInputRef.current?.click()}
                    icon={<ImageIcon size={15} />}
                  >
                    Upload from Gallery
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={handleOpenCamera}
                    disabled={cameraStarting}
                    icon={<Camera size={15} />}
                  >
                    {cameraStarting ? "Starting camera…" : "Use Camera"}
                  </Button>
                </div>
                <input
                  ref={mobileCameraInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  capture="environment"
                  onChange={handleFileChange}
                  style={{ display: "none" }}
                />
              </>
            )}
          </div>
        )}
      </div>

      {enableAiAnalysis && aiStatus === "analyzing" && (
        <div className="ai-status-banner analyzing">
          <span className="spinner" />
          <span>Analyzing garment with AI Vision &amp; preparing photo…</span>
        </div>
      )}

      {enableAiAnalysis && aiStatus === "rejected" && aiError && (
        <div className="ai-status-banner rejected" role="alert">
          <div className="ai-status-header">
            <AlertCircle size={17} />
            <span>{aiError}</span>
          </div>
        </div>
      )}

      {enableAiAnalysis && aiStatus === "error" && aiError && (
        <div className="ai-status-banner warning" role="alert">
          <div className="ai-status-header">
            <AlertCircle size={17} />
            <span>{aiError}</span>
          </div>
          <div className="ai-status-actions">
            {originalImageFile && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => runAiAnalysis(originalImageFile, originalImagePreview)}
                icon={<RotateCw size={14} />}
              >
                Retry AI Analysis
              </Button>
            )}
            <Button type="button" variant="secondary" onClick={handleManualEntrySwitch}>
              Continue Manually
            </Button>
          </div>
        </div>
      )}

      {enableAiAnalysis && aiStatus === "success" && (
        <div className="ai-status-banner success">
          <Check size={16} />
          <span>AI analysis complete! Review and edit any details below before adding.</span>
        </div>
      )}
    </div>
  );

  return (
    <form className="form clothing-form" onSubmit={handleSubmit}>
      {(fileError || cameraError || error) && (
        <ErrorAlert
          message={fileError || cameraError || error}
          onDismiss={
            fileError || cameraError
              ? () => {
                  setFileError("");
                  setCameraError("");
                }
              : undefined
          }
        />
      )}

      {enableAiAnalysis && renderPhotoSection()}

      <label>
        Name
        <input
          required
          maxLength={100}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Navy Blue Hoodie"
          autoFocus={!enableAiAnalysis}
        />
      </label>

      <div>
        <label style={{ display: "block", marginBottom: "8px" }}>Category</label>
        <div className="category-pill-selector">
          {CATEGORIES.map((cat) => {
            const IconComponent = cat.icon;
            const isSelected = category.toLowerCase() === cat.id.toLowerCase();
            return (
              <button
                key={cat.id}
                type="button"
                className={`category-selector-btn ${isSelected ? "selected" : ""}`}
                onClick={() => setCategory(cat.id)}
              >
                <IconComponent size={16} />
                <span>{cat.shortLabel}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div>
        <label>
          {enableAiAnalysis ? "Main Color" : "Color"}
          <input
            required
            maxLength={50}
            value={color}
            onChange={(e) => setColor(e.target.value)}
            placeholder="e.g. Navy Blue, White, Beige"
          />
        </label>
        <div className="quick-color-bubbles">
          {quickColors.map((c) => (
            <button
              key={c.name}
              type="button"
              className={`color-bubble ${color.toLowerCase() === c.name.toLowerCase() ? "active" : ""}`}
              onClick={() => setColor(c.name)}
              title={c.name}
              style={{
                backgroundColor: c.hex,
                border: c.border ? "1px solid #ddd" : "none",
              }}
            />
          ))}
        </div>
      </div>

      {(enableAiAnalysis ? (aiStatus === "success" || aiDetailsExpanded) : Boolean(initialAiDetails && aiDetailsExpanded)) && (
        <div className="ai-details-section">
          <div className="ai-details-header">
            <span>AI-Detected Details (Editable)</span>
            <button
              type="button"
              className="text-action-btn"
              onClick={clearAiAttributes}
            >
              Clear optional details
            </button>
          </div>
          <div className="ai-details-grid">
            <label>
              Secondary colours
              <input
                value={secondaryColors}
                onChange={(e) => setSecondaryColors(e.target.value)}
                placeholder="e.g. White, Grey"
              />
            </label>
            <label>
              Pattern / print
              <input
                value={pattern}
                onChange={(e) => setPattern(e.target.value)}
                placeholder="e.g. Solid, Striped"
              />
            </label>
            <label>
              Fit
              <input
                value={fit}
                onChange={(e) => setFit(e.target.value)}
                placeholder="e.g. Regular, Relaxed"
              />
            </label>
            <label>
              Sleeve length
              <input
                value={sleeveLength}
                onChange={(e) => setSleeveLength(e.target.value)}
                placeholder="e.g. Short, Long"
              />
            </label>
            <label>
              Neckline
              <input
                value={neckline}
                onChange={(e) => setNeckline(e.target.value)}
                placeholder="e.g. Crew neck, Collared"
              />
            </label>
            <label>
              Material
              <input
                value={material}
                onChange={(e) => setMaterial(e.target.value)}
                placeholder="e.g. Denim, Knit"
              />
            </label>
            <label>
              Presentation
              <select
                value={garmentPresentation}
                onChange={(e) => setGarmentPresentation(e.target.value)}
              >
                <option value="">Not specified</option>
                <option value="flat_lay">Flat-lay</option>
                <option value="hanger">On hanger</option>
                <option value="isolated">Isolated product</option>
                <option value="worn">Worn by person</option>
                <option value="held">Held in hands</option>
              </select>
            </label>
            <label>
              Distinctive details
              <input
                value={distinctiveDetails}
                onChange={(e) => setDistinctiveDetails(e.target.value)}
                placeholder="e.g. Chest pocket, Zipper"
              />
            </label>
          </div>
          <label>
            Description
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Natural-language description of the garment"
            />
          </label>
        </div>
      )}

      {!enableAiAnalysis && renderPhotoSection()}

      <div className="modal-actions">
        {onCancel && (
          <Button variant="secondary" type="button" onClick={onCancel}>
            Cancel
          </Button>
        )}
        <Button type="submit" disabled={busy || aiStatus === "analyzing"}>
          {busy ? "Saving…" : aiStatus === "analyzing" ? "Analyzing…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}

export function EmptyState({ icon, title, text, action }) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <h2>{title}</h2>
      <p>{text}</p>
      {action}
    </div>
  );
}

export function Loading({ message = "Loading…" }) {
  return (
    <div className="loading-state">
      <span className="spinner" />
      <span>{message}</span>
    </div>
  );
}
